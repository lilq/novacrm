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

import bisect
import io
import os
import re
import socket
import struct
import time
import zipfile
import zlib
from datetime import UTC, datetime, timedelta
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


_ZIP_LFH = struct.Struct("<4s5H3I2H")   # 本地文件头（30 字节定长 + 文件名 + extra）


def _measure_zip_streams(raw: bytes, zf: zipfile.ZipFile,
                         infos: list[zipfile.ZipInfo]) -> tuple[int, int, bool, str | None]:
    """按**真实数据流**核验解压量：返回 (真实解压总字节, 真实压缩总字节, 是否与头声明不符, 失败原因)。

    为什么不能只信 header：条目的 file_size / compress_size 是中央目录里的声明值，攻击者
    可以任意改写——声明 1000 字节、实为数百 MB 的解压炸弹能同时骗过「解压 ≤500MB」「压缩比
    >100」「条目 ≤1000」三项（I6 全量测试实证）。唯一可靠的口径是绕开声明值、把本地头之后的
    原始 deflate 流喂给解压器数输出。输出按块限量读取（decompress(max_length)）：纯色大文件的
    单块输入可膨胀上千倍，不限量会把 1MB 输入直接变成 1GB 内存。
    超过上限即停——CPU 与内存都以 ZIP_MAX_UNCOMPRESSED 为界。"""
    offsets = sorted(i.header_offset for i in infos)
    total_real = total_cmp = 0
    forged = False
    for i in infos:
        start = i.header_offset
        idx = bisect.bisect_right(offsets, start)
        nxt = offsets[idx] if idx < len(offsets) else zf.start_dir
        try:
            _, _ver, flags, method, _t, _d, _crc, _cs, _us, nlen, elen = _ZIP_LFH.unpack_from(raw, start)
        except struct.error:
            return total_real, total_cmp, forged, "ZIP 本地文件头损坏"
        data_start = start + _ZIP_LFH.size + nlen + elen
        if nxt < data_start:
            return total_real, total_cmp, forged, "ZIP 条目数据与目录重叠（结构损坏）"
        if flags & 0x1:
            return total_real, total_cmp, forged, f"ZIP 含加密条目 {i.filename[:60]!r}——无法核验解压量与内容，不接受"
        if method == 0:  # STORED：数据即明文，区间长度即真实量
            total_real += nxt - data_start
            total_cmp += nxt - data_start
        elif method == 8:  # DEFLATE：解到流结束，按声明值截断的解压会读不到真实量
            dec = zlib.decompressobj(-15)
            pos = data_start
            real = 0
            while pos < nxt and not dec.eof:
                chunk = raw[pos:min(pos + 1024 * 1024, nxt)]
                pos += len(chunk)
                try:
                    pending = chunk
                    while pending:
                        out = dec.decompress(pending, 4 * 1024 * 1024)
                        real += len(out)
                        pending = dec.unconsumed_tail
                        if total_real + real > ZIP_MAX_UNCOMPRESSED:
                            return total_real + real, total_cmp + pos - data_start, forged, None
                except zlib.error:
                    return total_real, total_cmp, forged, f"ZIP 条目 {i.filename[:60]!r} 数据流损坏"
            if not dec.eof:
                return total_real, total_cmp, forged, f"ZIP 条目 {i.filename[:60]!r} 数据流被截断"
            if real != i.file_size:
                forged = True
            total_real += real
            # 真实压缩量 = 实际消费的输入（流结束后的数据描述符/填充不计）
            total_cmp += (pos - data_start) - len(dec.unused_data)
        else:
            return total_real, total_cmp, forged, f"ZIP 条目 {i.filename[:60]!r} 使用不支持的压缩方法 {method}"
    return total_real, total_cmp, forged, None


def check_zip(raw: bytes, doc_type: str | None = None) -> list[str]:
    """ZIP 闸：条目数 / 解压总量 / 压缩比（zip-bomb）+ 条目名（路径穿越/符号链接）+ OOXML 主部件。
    docx/xlsx/pptx 同为 zip 容器，与 .zip 一并过闸，另按 doc_type 校验主部件存在。

    解压量与压缩比按真实数据流计算（见 _measure_zip_streams）；头声明值只作快速预判。"""
    if not (raw[:4].startswith(b"PK\x03\x04") or raw[:4].startswith(b"PK\x05\x06")):
        return []
    issues: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            infos = zf.infolist()
            names = set(zf.namelist())
            if len(infos) > ZIP_MAX_ENTRIES:
                issues.append(f"ZIP 条目 {len(infos)} > {ZIP_MAX_ENTRIES}")
            for i in infos:
                name = i.filename
                # 下游解包器（含 docx/xlsx 解析库）若按条目名落盘，../ 或绝对路径可写出目标目录
                if name.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:[\\/]", name) \
                        or ".." in name.replace("\\", "/").split("/"):
                    issues.append(f"ZIP 条目名含路径穿越/绝对路径：{name[:80]!r}")
                    break
            if any((i.external_attr >> 16) & 0o170000 == 0o120000 for i in infos):
                issues.append("ZIP 含符号链接条目——不接受（可借链接指向容器内任意文件）")
            real_unc, real_cmp, forged, failure = _measure_zip_streams(raw, zf, infos)
            if failure:
                issues.append(failure)
            if real_unc > ZIP_MAX_UNCOMPRESSED:
                issues.append(f"ZIP 解压后 {real_unc} 字节 > {ZIP_MAX_UNCOMPRESSED}")
            if forged:
                issues.append("ZIP 头声明尺寸与实际解压量不符（伪造 header 的解压炸弹）")
            ratio = real_unc / (real_cmp or 1)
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
# 名字对象后可跟的分隔符：空白 / [ ( < > ] } %（`/OpenAction<<`、`/JS>>` 都是合法写法）。
_PDF_NAME_END = rb"(?=[\s/\[(<>\]}%])"
_PDF_ACTIVE_OBJECTS = (
    (re.compile(rb"/JavaScript" + _PDF_NAME_END), "/JavaScript"),
    (re.compile(rb"/JS" + _PDF_NAME_END), "/JS"),
    (re.compile(rb"/OpenAction" + _PDF_NAME_END), "/OpenAction"),
    (re.compile(rb"/Launch" + _PDF_NAME_END), "/Launch"),
    (re.compile(rb"/AA" + _PDF_NAME_END), "/AA"),
    (re.compile(rb"/SubmitForm" + _PDF_NAME_END), "/SubmitForm"),
    (re.compile(rb"/ImportData" + _PDF_NAME_END), "/ImportData"),
)
# 字节流正则只对「长且特定」的令牌可信：/JS /AA /Launch 之类 2~5 字节令牌在二进制流数据里
# 有不可忽略的随机命中概率，仅在拿不到结构化结果时才作兜底。
_PDF_RAW_HIGH_SPECIFICITY = {"/JavaScript", "/OpenAction", "/SubmitForm", "/ImportData"}
_PDF_RAW_PATTERNS = {label: pattern for pattern, label in _PDF_ACTIVE_OBJECTS}
# 结构化遍历（pypdf 对象图）要找的键与动作类型——命中任意一处即为可执行/自动动作入口
_PDF_DANGER_KEYS = {"/OpenAction", "/AA", "/JavaScript", "/JS", "/XFA", "/RichMedia",
                    "/Launch", "/SubmitForm", "/ImportData"}
_PDF_DANGER_ACTIONS = {"/JavaScript", "/Launch", "/SubmitForm", "/ImportData", "/GoToR", "/GoToE", "/Rendition"}
_PDF_DANGER_NAMES = _PDF_DANGER_KEYS | _PDF_DANGER_ACTIONS
# 名字对象允许 #xx 十六进制转义（PDF 32000-1 §7.3.5）：/Open#41ction 与 /OpenAction 等价，
# 字面正则看不到前者。只捞「含 # 的名字 token」再解码比对，避免对整份文件做替换拷贝。
_PDF_ESCAPED_NAME = re.compile(rb"/[A-Za-z0-9#.]{0,3}#[A-Za-z0-9#.]{0,60}")
_PDF_HEX_ESCAPE = re.compile(rb"#([0-9A-Fa-f]{2})")


def _pdf_escaped_names(raw: bytes) -> set[str]:
    """文件中以 #xx 转义形态出现的名字对象（解码后），用于识别被转义隐藏的危险对象。"""
    found: set[str] = set()
    for m in _PDF_ESCAPED_NAME.finditer(raw):
        try:
            decoded = _PDF_HEX_ESCAPE.sub(lambda h: bytes([int(h.group(1), 16)]), m.group(0)[1:])
        except ValueError:
            continue
        found.add("/" + decoded.decode("latin-1"))
    return found


def _pdf_structural_active_objects(reader) -> tuple[set[str], bool]:
    """沿文档对象图（Catalog → 页面树 / 注释 / 表单 / 名字树 / 动作链）遍历，返回 (命中的危险对象, 是否遍历完整)。

    为什么必须解析而不是对字节做正则：PDF 1.5+ 可把任何非流对象放进 Flate 压缩的对象流
    （ObjStm），Catalog 的 /OpenAction、JavaScript 动作字典在文件里根本没有明文——「另存为优化
    PDF」即得此形态，I6 全量测试实证这类文件 100% 穿过字面正则。"""
    found: set[str] = set()
    seen: set[tuple[int, int]] = set()
    complete = True

    def walk(obj, depth: int) -> None:
        nonlocal complete
        if depth > 48 or len(seen) > 20000:
            complete = False  # 超出遍历预算：标「未能完整检查」，交调用方按兜底口径从严
            return
        try:
            data = obj.get_object() if hasattr(obj, "get_object") else obj
        except Exception:
            complete = False
            return
        ref = getattr(data, "indirect_reference", None)
        if ref is not None:
            key = (getattr(ref, "idnum", 0), getattr(ref, "generation", 0))
            if key in seen:
                return
            seen.add(key)
        if isinstance(data, dict):
            for k, v in data.items():
                if k in _PDF_DANGER_KEYS:
                    found.add(str(k))
                elif k == "/S" and str(v) in _PDF_DANGER_ACTIONS:
                    found.add(str(v))
                walk(v, depth + 1)
        elif isinstance(data, (list, tuple)):
            for v in data:
                walk(v, depth + 1)

    try:
        walk(reader.trailer["/Root"], 0)
        for page in reader.pages:
            walk(page, 0)
    except Exception:
        complete = False
    return found, complete


def check_pdf(raw: bytes) -> list[str]:
    """PDF 闸：页数 ≤2000 + 嵌入 JS/OpenAction/Launch/AA/表单动作等可执行入口检测。

    两层：pypdf 结构化遍历（权威，能看进对象流）+ 字节流正则（解析失败时的兜底；解析完整时只采信
    高特定度令牌，避免二进制流数据随机命中短令牌误杀）+ 转义名字识别。
    需口令的加密 PDF 无法做结构安检、后续解析链同样读不出——直接拒收；仅设了权限口令（空用户
    口令可打开）的 PDF 解密后照常检查。"""
    if not raw[:5].startswith(b"%PDF-"):
        return []
    issues: list[str] = []
    structural: set[str] = set()
    parsed = False
    try:
        from pypdf import PasswordType, PdfReader

        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted and reader.decrypt("") == PasswordType.NOT_DECRYPTED:
            return ["PDF 已加密（需口令）——无法执行结构安检与文本解析，不接受"]
        n = len(reader.pages)
        if n > PDF_MAX_PAGES:
            issues.append(f"PDF 页数 {n} > {PDF_MAX_PAGES}")
        structural, parsed = _pdf_structural_active_objects(reader)
    except Exception:
        parsed = False
    if not parsed:
        n = raw.count(b"/Type /Page") + raw.count(b"/Type/Page")
        if n > PDF_MAX_PAGES:
            issues.append(f"PDF 页数（估算）{n} > {PDF_MAX_PAGES}")
    danger = set(structural) | (_pdf_escaped_names(raw) & _PDF_DANGER_NAMES)
    if not parsed:
        danger |= {label for pattern, label in _PDF_ACTIVE_OBJECTS if pattern.search(raw)}
    else:
        danger |= {label for label in _PDF_RAW_HIGH_SPECIFICITY if _PDF_RAW_PATTERNS[label].search(raw)}
    if danger:
        issues.append(
            f"PDF 含可执行/自动动作入口 {sorted(danger)}——嵌入脚本/自动动作拒绝（SECURITY §5.1）")
    return issues


# ── ④ ClamAV 同步闸（clamd INSTREAM 协议，纯 socket，超时 10s） ─────────────
def _clamd_addr() -> tuple[str, int] | None:
    addr = os.environ.get("NOVA_CLAMAV_ADDR", "")
    return tuple(addr.rsplit(":", 1)) if addr and ":" in addr else None  # type: ignore[return-value]


_MONTHS = {m: i for i, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), start=1)}
_VERSION_TS = re.compile(r"(\w{3}) (\w{3}) (\d{1,2}) (\d{2}):(\d{2}):(\d{2}) (\d{4})")
_db_stale_cache: tuple[float, bool | None] | None = None  # (取数时刻 monotonic, 结论)；None = 无法判定
_DB_STALE_CACHE_S = 60


def clamav_db_stale() -> bool | None:
    """病毒库是否超 24h 未更新：取 clamd `VERSION` 应答的第三段（daily 库构建时间，UTC）。
    返回 None = 无法判定（clamd 未配置/不可达）。

    为什么不能看库文件 mtime：/var/lib/clamav 卷只挂在 clamav 容器上，api / file-worker 容器里该
    路径不存在——按 mtime 判断在这套拓扑下恒为 False，「病毒库 24h 未更新告警」从未生效
    （I6 全量测试实证：库已 5 天未更新而系统无任何标记）。VERSION 由 clamd 自身上报，不依赖共享卷。
    结果缓存 60s：每次上传都发一次 VERSION 往返没有必要。"""
    global _db_stale_cache
    addr = _clamd_addr()
    if addr is None:
        return None
    now = time.monotonic()
    if _db_stale_cache is not None and now - _db_stale_cache[0] < _DB_STALE_CACHE_S:
        return _db_stale_cache[1]
    stale: bool | None = None
    try:
        with socket.create_connection(addr, timeout=3) as sock:
            sock.sendall(b"zVERSION\x00")
            sock.settimeout(3)
            buf = b""
            while b"\x00" not in buf and b"\n" not in buf:
                part = sock.recv(256)
                if not part:
                    break
                buf += part
        # 形如 ClamAV 1.4.7/28188/Thu Nov 19 06:24:39 2026（月份为 C locale 英文缩写，手工映射不依赖进程 locale）
        m = _VERSION_TS.search(buf.decode("utf-8", "replace"))
        if m:
            mon = _MONTHS.get(m.group(2))
            if mon is not None:
                built = datetime(int(m.group(7)), mon, int(m.group(3)), int(m.group(4)),
                                 int(m.group(5)), int(m.group(6)), tzinfo=UTC)
                stale = (datetime.now(UTC) - built) > timedelta(seconds=CLAMAV_STALE_S)
    except (OSError, ValueError):
        stale = None
    _db_stale_cache = (now, stale)
    return stale


def clamav_scan(raw: bytes) -> tuple[str, str]:
    """INSTREAM 扫描。返回 (status, detail)：clean / infected(sig) / error(reason)。

    线协议（clamd docs §Instream）：命令 `zINSTREAM\0`（z 前缀 = NUL 结尾，命令大小写敏感），
    随后 `<4 字节大端长度><块>` 直到一个零长度块；应答 `stream: OK` 或 `stream: <签名> FOUND`。
    此前实现发的是 `zinSTREAM\n`——clamd 一律回 `UNKNOWN COMMAND`，且应答按 `startswith("OK")`
    判断（实际是 `stream: OK`）永远判不成 clean：只要给进程配上 clamd，enforce 模式下**所有
    上传都被拒**、permissive 下全部隔离。此前未暴露，只因 dev 的 api 进程没配 clamd、用例只
    断言了「未配置 → pending 放行」这一条路径（I6 全量测试对线上 clamd 实测发现）。

    10s 是**总预算**而非单次 socket 操作超时：原实现每块 send/recv 各自 10s，200MB 标书包
    理论上可占用数分钟——「同步闸 10s 超时→隔离」名存实亡（I6 全量测试发现）。
    """
    addr = _clamd_addr()
    if addr is None:
        return "error", "clamd 未配置（NOVA_CLAMAV_ADDR 为空）"
    deadline = time.monotonic() + CLAMAV_TIMEOUT_S
    try:
        with socket.create_connection(addr, timeout=CLAMAV_TIMEOUT_S) as sock:
            sock.sendall(b"zINSTREAM\x00")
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
            # 应答以 NUL 结尾（z 命令族）：此前按 "\n" 判结束——clamd 从不发换行，即使命令正确也会等到超时
            while b"\x00" not in buf:
                sock.settimeout(max(0.1, deadline - time.monotonic()))
                part = sock.recv(4096)
                if not part:
                    break
                buf += part
            resp = buf.replace(b"\x00", b"").decode("utf-8", "replace").strip()
            verdict = resp.split(":", 1)[-1].strip()  # 去掉 "stream: " 前缀
            if verdict == "OK":
                return "clean", "clamd OK"
            if "FOUND" in resp:
                sig = verdict.replace("FOUND", "").strip()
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
        if clamav_db_stale():
            res.detail["virus_db_stale"] = True  # 24h 未更新——扫描通过不等于可信，巡检/告警消费（TECH §1.2ter）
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
