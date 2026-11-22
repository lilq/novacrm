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


def detect_type(file_name: str, mime: str | None, head: bytes) -> str:
    """三重判定：扩展名 + MIME + 魔数一致才放行；不一致 = type_mismatch（伪装 pdf 的 zip 拒）。"""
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
            return t
        # 有魔数但未命中：此类型的扩展名/MIME 匹配但内容不符 → 伪装嫌疑
        raise ValueError(f"文件内容与扩展名 {ext} 不一致——类型伪装拒绝（type_mismatch，SECURITY §5.1 三重判定）")
    raise ValueError(f"不支持的文件类型 {ext or (mime or 'unknown')}（扩展名+MIME 白名单外）")


def check_zip(raw: bytes) -> list[str]:
    """ZIP 闸：条目数 / 解压总量 / 压缩比（zip-bomb）。非 zip 文件返回空。"""
    if not (raw[:4].startswith(b"PK\x03\x04") or raw[:4].startswith(b"PK\x05\x06")):
        return []
    issues: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            infos = zf.infolist()
            if len(infos) > ZIP_MAX_ENTRIES:
                issues.append(f"ZIP 条目 {len(infos)} > {ZIP_MAX_ENTRIES}")
            total_unc = sum(i.file_size for i in infos)
            total_cmp = sum(i.compress_size for i in infos) or 1
            if total_unc > ZIP_MAX_UNCOMPRESSED:
                issues.append(f"ZIP 解压后 {total_unc} 字节 > {ZIP_MAX_UNCOMPRESSED}")
            ratio = total_unc / total_cmp
            if ratio > ZIP_BOMB_RATIO:
                issues.append(f"ZIP 压缩比 {ratio:.0f} > {ZIP_BOMB_RATIO}——zip-bomb 拒绝")
            # 嵌套 zip 只查一层炸弹（递归解包随 I8 加固）
    except zipfile.BadZipFile as exc:
        issues.append(f"ZIP 结构损坏：{exc}")
    return issues


def check_pdf(raw: bytes) -> list[str]:
    """PDF 闸：页数 ≤2000 + 嵌入 JS/OpenAction 检测（禁脚本；剥离随 file-worker 深度清洗）。"""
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
    for kw in (b"/OpenAction", b"/JS", b"/JavaScript"):
        if kw in raw:
            issues.append(f"PDF 含危险对象 {kw.decode()}——嵌入脚本拒绝（SECURITY §5.1）")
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
    """INSTREAM 扫描。返回 (status, detail)：clean / infected(sig) / error(reason)。"""
    addr = _clamd_addr()
    if addr is None:
        return "error", "clamd 未配置（NOVA_CLAMAV_ADDR 为空）"
    try:
        with socket.create_connection(addr, timeout=CLAMAV_TIMEOUT_S) as sock:
            sock.sendall(b"zinSTREAM\n")
            # INSTREAM 分块：<len(4BE)><chunk>...，末尾 0 长度块
            view = memoryview(raw)
            CH = 64 * 1024
            for off in range(0, len(view), CH):
                chunk = view[off:off + CH]
                sock.sendall(struct.pack("!L", len(chunk)) + chunk)
            sock.sendall(struct.pack("!L", 0))
            buf = b""
            while b"\n" not in buf:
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
        res.doc_type = detect_type(file_name, mime, raw[:16])
    except ValueError as exc:
        res.decision = "reject"
        res.reasons.append(str(exc))
        res.detail["event"] = "type_mismatch"
        return res
    # ③ ZIP / PDF 结构闸
    if issues := check_zip(raw):
        res.decision = "reject"
        res.reasons += issues
        res.detail["event"] = "zip_bomb" if any("压缩比" in x for x in issues) else "zip_limit"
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
