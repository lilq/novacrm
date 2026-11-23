"""上传统一闸门（I6；AI_SECURITY §5.1 七步——所有上传入口共用：附件/标书/KB 导入/语音/OCR）。

步骤：① 大小（默认 50MB / 标书包 200MB）→ ② 类型三重判定（扩展名+MIME+魔数，不一致
= type_mismatch 拒）→ ③ ZIP 闸（解压 ≤500MB、条目 ≤1000、压缩比 >100 判 zip-bomb）+
PDF 闸（页 ≤2000、禁嵌入 JS/OpenAction）→ ④ ClamAV 同步闸（10s 超时→隔离+异步复检，
禁「没扫完先入库」）→ ⑤~⑦ 落盘/入库/隔离由调用方按 GateResult 处理。

fail-closed： ClamAV enforce 模式（生产）扫描器不可达即拒；dev permissive 记审计放行并标
scan_status=pending（待 file-worker 异步复检）。病毒库 24h 未更新 = ping 返回的
last-scan 时间戳检查（TECH §1.2ter；超期记 security_event 告警由 OPS 巡检消费）。
"""
from __future__ import annotations

import io
import os
import re
import socket
import struct
import time
import zipfile
from dataclasses import dataclass, field

from .config import get_settings

# ── ① 大小（AI_SECURITY §5.1 步骤 3；〔T104〕） ──────────────────────────────
LIMIT_DEFAULT = 50 * 1024 * 1024     # 50MB
LIMIT_TENDER_PACKAGE = 200 * 1024 * 1024  # 标书包 200MB（按套餐）
ZIP_MAX_UNCOMPRESSED = 500 * 1024 * 1024  # 解压后 ≤500MB
ZIP_MAX_ENTRIES = 1000                    # 条目 ≤1000
ZIP_BOMB_RATIO = 100                      # 压缩比 >100 判 zip-bomb
PDF_MAX_PAGES = 2000                      # 页 ≤2000
CLAMAV_TIMEOUT_S = 10                     # 同步闸超时 → 隔离 + 异步复检
CLAMAV_STALE_S = 24 * 3600                # 病毒库 24h 未更新告警

# ── ② 三重判定：扩展名白名单 + MIME + 魔数（纯 Python 魔数表，免 libmagic 依赖） ──
FILE_TYPES: dict[str, dict] = {
    "pdf":  {"ext": {".pdf"}, "mime": {"application/pdf", "application/octet-stream", "application/x-download"},
             "magic": [b"%PDF-"]},
    "zip":  {"ext": {".zip"}, "mime": {"application/zip", "application/x-zip-compressed", "application/octet-stream"},
             "magic": [b"PK\x03\x04", b"PK\x05\x06"]},
    "docx": {"ext": {".docx"}, "mime": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/octet-stream", "application/zip"},
             "magic": [b"PK\x03\x04"]},
    "xlsx": {"ext": {".xlsx"}, "mime": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/octet-stream", "application/zip"},
             "magic": [b"PK\x03\x04"]},
    "pptx": {"ext": {".pptx"}, "mime": {"application/vnd.openxmlformats-officedocument.presentationml.presentation", "application/octet-stream", "application/zip"},
             "magic": [b"PK\x03\x04"]},
    "doc":  {"ext": {".doc"}, "mime": {"application/msword", "application/octet-stream"}, "magic": [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"]},
    "xls":  {"ext": {".xls"}, "mime": {"application/vnd.ms-excel", "application/octet-stream"}, "magic": [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"]},
    "md":   {"ext": {".md", ".markdown"}, "mime": {"text/markdown", "text/plain", "application/octet-stream"}, "magic": []},
    "txt":  {"ext": {".txt"}, "mime": {"text/plain", "application/octet-stream"}, "magic": []},
    "png":  {"ext": {".png"}, "mime": {"image/png", "application/octet-stream"}, "magic": [b"\x89PNG\r\n\x1a\n"]},
    "jpg":  {"ext": {".jpg", ".jpeg"}, "mime": {"image/jpeg", "application/octet-stream"}, "magic": [b"\xff\xd8\xff"]},
    "mp3":  {"ext": {".mp3"}, "mime": {"audio/mpeg", "audio/mp3", "application/octet-stream"}, "magic": [b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"]},
    "wav":  {"ext": {".wav"}, "mime": {"audio/wav", "audio/x-wav", "audio/wave", "application/octet-stream"}, "magic": [b"RIFF"]},
    "m4a":  {"ext": {".m4a", ".mp4", ".m4v"}, "mime": {"audio/mp4", "audio/m4a", "video/mp4", "application/octet-stream"}, "magic": [b"ftyp"]},
    "amr":  {"ext": {".amr"}, "mime": {"audio/amr", "application/octet-stream"}, "magic": [b"#!AMR"]},
    "csv":  {"ext": {".csv"}, "mime": {"text/csv", "application/csv", "text/plain", "application/octet-stream"}, "magic": []},
}

# OOXML 容器必须含对应主部件：docx/xlsx/pptx 魔数同为 PK\x03\x04，只看魔数分不出彼此——
# 「改了扩展名的 docx」会被当成 xlsx 放行（类型伪装缺口，I6 全量测试发现）
OOXML_MAIN_PART = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}

# 用途 → 允许类型（声明式约束 SECURITY §5.1 步骤 1：purpose 即调用方声明的预期用途）。
# 此前任何用途都收任意白名单类型——purpose=voice 可传 PDF、purpose=ocr_card 可传压缩包。
_DOCS = {"pdf", "zip", "docx", "xlsx", "pptx", "doc", "xls", "md", "txt", "csv", "png", "jpg"}
PURPOSE_TYPES: dict[str, set[str]] = {
    "attach": _DOCS, "tender": _DOCS, "tender_package": _DOCS,   # 标书包：可含 zip/图纸扫描件
    "kb": {"md", "txt", "pdf", "docx"},                           # 知识文档（解析面 md/txt/pdf，docx 随 I6 解析）
    "voice": {"wav", "m4a", "mp3", "amr"},                        # 语音（会议/拜访录音）
    "ocr_card": {"png", "jpg", "pdf"},                            # 名片/招标文件拍照
    "import": {"xlsx", "csv"},                                    # 线索导入向导（P06；禁启用宏的 xlsm）
}


@dataclass
class GateResult:
    """闸门结论：allow（可入库）/ quarantine（隔离 + 异步复检）/ reject（拒收）。"""
    decision: str = "allow"
    doc_type: str | None = None
    scan_status: str = "clean"        # clean / pending / quarantined / infected / error
    quarantined: int = 0              # 1 = 隔离区（不可下载/转写）；pending（未扫描）不隔离
    reasons: list[str] = field(default_factory=list)
    detail: dict = field(default_factory=dict)

    @property
    def ok_for_ingest(self) -> bool:
        return self.decision == "allow"


def _ext_of(name: str) -> str:
    dot = name.rfind(".")
    return name[dot:].lower() if dot >= 0 else ""


def check_size(raw_len: int, purpose: str) -> list[str]:
    limit = LIMIT_TENDER_PACKAGE if purpose in ("tender", "tender_package") else LIMIT_DEFAULT
    if raw_len > limit:
        return [f"文件过大（{raw_len} 字节 > 上限 {limit}；purpose={purpose}，SECURITY §5.1）"]
    return []


# 已知二进制魔数（反伪装表）：文本类扩展名（md/txt/csv）的内容命中任何一条 → 伪装拒绝。
# 仅查 NUL 会漏掉「PDF 文本层伪装 md」这类 ASCII 二进制（K11 E2E 实证）；MZ（PE）要求后随
# NUL 才判定——正常文本行首 "MZ" 两个字母不误杀。
_KNOWN_BINARY_MAGIC = (
    b"%PDF-", b"PK\x03\x04", b"PK\x05\x06", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
    b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"RIFF", b"\x7fELF", b"#!AMR", b"ID3",
    b"\x1f\x8b",  # gzip
)


def _text_looks_binary(head: bytes) -> bool:
    """文本类（无魔数可验）的兜底：内容命中已知二进制魔数，或首部含 NUL 字节 → 伪装。"""
    if b"\x00" in head:
        return True
    for magic in _KNOWN_BINARY_MAGIC:
        if head.startswith(magic):
            return True
    return head.startswith(b"MZ") and b"\x00" in head[:512]  # PE 可执行体


def detect_type(file_name: str, mime: str | None, head: bytes) -> str:
    """三重判定：扩展名 + MIME + 魔数一致才放行；不一致 = type_mismatch（伪装 pdf 的 zip 拒）。

    head 为文件首部（调用方给 ≥4KB）：魔数只看前 16 字节，文本类另做二进制嗅探。
    """
    ext = _ext_of(file_name)
    for t, spec in FILE_TYPES.items():
        if ext not in spec["ext"]:
            continue
        if mime is not None and mime != "" and mime not in spec["mime"]:
            continue  # MIME 不匹配此类型则看下一类型
        for magic in spec["magic"]:
            if magic == b"ftyp":
                if len(head) >= 8 and head[4:8] == b"ftyp":
                    return t
                continue
            if head.startswith(magic):
                return t
        if not spec["magic"]:  # 文本类无魔数
            if _text_looks_binary(head):
                raise ValueError(f"文件内容为二进制（含 NUL 字节）与扩展名 {ext} 不一致——类型伪装拒绝（type_mismatch）")
            return t
        # 有魔数但未命中：此类型的扩展名/MIME 匹配但内容不符 → 伪装嫌疑
        raise ValueError(f"文件内容与扩展名 {ext} 不一致——类型伪装拒绝（type_mismatch，SECURITY §5.1 三重判定）")
    raise ValueError(f"不支持的文件类型 {ext or (mime or 'unknown')}（扩展名+MIME 白名单外）")


def check_zip(raw: bytes, doc_type: str | None = None) -> list[str]:
    """ZIP 闸：条目数 / 解压总量 / 压缩比（zip-bomb）+ OOXML 主部件。docx/xlsx/pptx 同为 zip 容器，
    与 .zip 一并过闸（条目/解压量/压缩比对它们同样适用），另按 doc_type 校验主部件存在。"""
    if not (raw[:4].startswith(b"PK\x03\x04") or raw[:4].startswith(b"PK\x05\x06")):
        return []
    issues: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            infos = zf.infolist()
            names = set(zf.namelist())
            if len(infos) > ZIP_MAX_ENTRIES:
                issues.append(f"ZIP 条目 {len(infos)} > {ZIP_MAX_ENTRIES}")
            total_unc = sum(i.file_size for i in infos)
            total_cmp = sum(i.compress_size for i in infos) or 1
            if total_unc > ZIP_MAX_UNCOMPRESSED:
                issues.append(f"ZIP 解压后 {total_unc} 字节 > {ZIP_MAX_UNCOMPRESSED}")
            ratio = total_unc / total_cmp
            if ratio > ZIP_BOMB_RATIO:
                issues.append(f"ZIP 压缩比 {ratio:.0f} > {ZIP_BOMB_RATIO}——zip-bomb 拒绝")
            main_part = OOXML_MAIN_PART.get(doc_type or "")
            if main_part and main_part not in names:
                issues.append(
                    f"OOXML 容器缺少主部件 {main_part}——与扩展名 .{doc_type} 不符（类型伪装拒绝，type_mismatch）")
            # 嵌套 zip 只查一层炸弹（递归解包随 I8 加固）
    except zipfile.BadZipFile as exc:
        issues.append(f"ZIP 结构损坏：{exc}")
    return issues


# PDF 禁嵌入脚本/OpenAction（SECURITY §5.1 步骤 3）。按名字对象匹配而非裸子串：
# 裸搜 `/JS` 会误伤 `/JSP`、流数据里的随机字节；`/AA`（额外动作）/`/Launch` 同属可执行动作入口。
_PDF_ACTIVE_OBJECTS = (
    (re.compile(rb"/JavaScript(?=[\s/\[(<])"), "/JavaScript"),
    (re.compile(rb"/JS(?=[\s/\[(<])"), "/JS"),
    (re.compile(rb"/OpenAction(?=[\s/\[(<])"), "/OpenAction"),
    (re.compile(rb"/Launch(?=[\s/\[(<])"), "/Launch"),
    (re.compile(rb"/AA(?=[\s/\[(<])"), "/AA"),
)


def check_pdf(raw: bytes) -> list[str]:
    """PDF 闸：页数 ≤2000 + 嵌入 JS/OpenAction/Launch/AA 检测（禁脚本；剥离随 file-worker 深度清洗）。"""
    if not raw[:5].startswith(b"%PDF-"):
        return []
    issues: list[str] = []
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(raw))
        n = len(reader.pages)
        if n > PDF_MAX_PAGES:
            issues.append(f"PDF 页数 {n} > {PDF_MAX_PAGES}")
    except Exception:
        n = raw.count(b"/Type /Page") + raw.count(b"/Type/Page")
        if n > PDF_MAX_PAGES:
            issues.append(f"PDF 页数（估算）{n} > {PDF_MAX_PAGES}")
    for pattern, label in _PDF_ACTIVE_OBJECTS:
        if pattern.search(raw):
            issues.append(f"PDF 含危险对象 {label}——嵌入脚本/自动动作拒绝（SECURITY §5.1）")
            break
    return issues


# ── ④ ClamAV 同步闸（clamd INSTREAM 协议，纯 socket，超时 10s） ─────────────
def _clamd_addr() -> tuple[str, int] | None:
    addr = os.environ.get("NOVA_CLAMAV_ADDR", "")
    return tuple(addr.rsplit(":", 1)) if addr and ":" in addr else None  # type: ignore[return-value]


def clamav_ping_stale() -> bool:
    """病毒库是否超 24h 未更新（clamd PING 返回无时间戳，用 /STATS 太重——走 freshclam
    落库文件的 mtime；容器内共享卷 /var/lib/clamav）。超期 = True（告警口径）。"""
    for p in ("/var/lib/clamav/main.cvd", "/var/lib/clamav/main.cld", "/var/lib/clamav/daily.cvd", "/var/lib/clamav/daily.cld"):
        if os.path.exists(p):
            return (time.time() - os.path.getmtime(p)) > CLAMAV_STALE_S
    return False  # 找不到库文件（开发环境无 clamav 卷）→ 不在此处告警


def clamav_scan(raw: bytes) -> tuple[str, str]:
    """INSTREAM 扫描。返回 (status, detail)：clean / infected(sig) / error(reason)。

    10s 是**总预算**而非单次 socket 操作超时：原实现每块 send/recv 各自 10s，200MB 标书包
    理论上可占用数分钟——「同步闸 10s 超时→隔离」名存实亡（I6 全量测试发现）。
    """
    addr = _clamd_addr()
    if addr is None:
        return "error", "clamd 未配置（NOVA_CLAMAV_ADDR 为空）"
    deadline = time.monotonic() + CLAMAV_TIMEOUT_S
    try:
        with socket.create_connection(addr, timeout=CLAMAV_TIMEOUT_S) as sock:
            sock.sendall(b"zinSTREAM\n")
            # INSTREAM 分块：<len(4BE)><chunk>...，末尾 0 长度块
            view = memoryview(raw)
            CH = 64 * 1024
            for off in range(0, len(view), CH):
                chunk = view[off:off + CH]
                sock.settimeout(max(0.1, deadline - time.monotonic()))
                sock.sendall(struct.pack("!L", len(chunk)) + chunk)
            sock.settimeout(max(0.1, deadline - time.monotonic()))
            sock.sendall(struct.pack("!L", 0))
            buf = b""
            while b"\n" not in buf:
                sock.settimeout(max(0.1, deadline - time.monotonic()))
                part = sock.recv(4096)
                if not part:
                    break
                buf += part
            resp = buf.decode("utf-8", "replace").strip()
            if resp.startswith("OK"):
                return "clean", "clamd OK"
            if "FOUND" in resp:
                sig = resp.split(":", 1)[-1].replace("FOUND", "").strip()
                return "infected", sig or "INFECTED"
            return "error", resp or "空响应"
    except socket.timeout:
        return "error", f"clamd 扫描超时（>{CLAMAV_TIMEOUT_S}s）"
    except OSError as exc:
        return "error", f"clamd 不可达：{exc}"


def run_gate(file_name: str, mime: str | None, raw: bytes, purpose: str = "attach",
             *, enforce_clamav: bool | None = None) -> GateResult:
    """统一七步闸门（①②③④；⑤⑥⑦ 落盘/入库/隔离由调用方执行）。"""
    res = GateResult(detail={"purpose": purpose, "size": len(raw)})
    if (enforce := enforce_clamav) is None:
        # 默认：prod=enforce（扫描不可达即拒）；dev=permissive（隔离+异步复检）
        mode = os.environ.get("NOVA_CLAMAV_MODE", "enforce" if get_settings().env == "prod" else "permissive")
        enforce = mode == "enforce"

    # ① 大小
    if issues := check_size(len(raw), purpose):
        res.decision = "reject"
        res.reasons += issues
        return res
    # ② 三重判定
    try:
        res.doc_type = detect_type(file_name, mime, raw[:8192])
    except ValueError as exc:
        res.decision = "reject"
        res.reasons.append(str(exc))
        res.detail["event"] = "type_mismatch"
        return res
    # ②b 用途 × 类型：声明式约束（purpose=voice 只收音频、ocr_card 只收图片/扫描件…）
    allowed = PURPOSE_TYPES.get(purpose)
    if allowed is not None and res.doc_type not in allowed:
        res.decision = "reject"
        res.reasons.append(
            f"用途 {purpose} 不接受 {res.doc_type} 类型（允许：{', '.join(sorted(allowed))}）")
        res.detail["event"] = "purpose_type_mismatch"
        return res
    # ③ ZIP / PDF 结构闸（OOXML 同为 zip 容器，一并过条目/解压量/压缩比闸并校验主部件）
    if issues := check_zip(raw, res.doc_type):
        res.decision = "reject"
        res.reasons += issues
        res.detail["event"] = ("zip_bomb" if any("压缩比" in x for x in issues)
                               else "type_mismatch" if any("OOXML" in x for x in issues) else "zip_limit")
        return res
    if issues := check_pdf(raw):
        res.decision = "reject"
        res.reasons += issues
        res.detail["event"] = "pdf_risk"
        return res
    # ④ ClamAV 同步闸
    status, detail = clamav_scan(raw)
    if status == "clean":
        res.scan_status = "clean"
        res.detail["scan"] = detail
        if clamav_ping_stale():
            res.detail["virus_db_stale"] = True  # 24h 未更新——告警由巡检消费（TECH §1.2ter）
    elif status == "infected":
        res.decision = "quarantine"
        res.scan_status = "infected"
        res.reasons.append(f"病毒扫描命中：{detail}")
        res.detail["scan"] = detail
    else:  # error：未配置（dev）→ pending 放行标未扫描；超时/不可达 → 隔离 + 异步复检
        if enforce:
            res.decision = "reject"
            res.reasons.append(f"病毒扫描未完成且为 enforce 模式：{detail}")
            res.scan_status = "error"
        elif "未配置" in detail:
            # dev 无 clamd：文件可用但标 pending（未扫描）——审计留痕 + 巡检消费（OPS §6.3）；
            # 生产 enforce 下不会走到这里。quarantined=0 以免阻断解析/转写链路。
            res.decision = "allow"
            res.scan_status = "pending"
            res.reasons.append("病毒扫描未配置（dev permissive）——标 pending 待复检")
            res.detail["scan"] = detail
        else:
            res.decision = "quarantine"
            res.scan_status = "pending"
            res.quarantined = 1
            res.reasons.append(f"扫描超时/不可达（permissive，隔离待复检）：{detail}")
            res.detail["scan"] = detail
    return res
