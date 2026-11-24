"""I6 全量测试加固轮单测（2026-11-24）：上传统一闸门绕过 + local_only 显式参数放宽。

每个用例对应一处修复前可复现的缺陷（先红后绿）：
- ZIP 闸只信压缩包头声明的尺寸：伪造 header 的解压炸弹可绕过「解压 ≤500MB / 压缩比」
- PDF 危险对象检测是对原始字节做正则：PDF 1.5+ 把 Catalog/Action 放进压缩对象流即可隐藏；
  名字对象的 #xx 十六进制转义（/Open#41ction）同样躲过正则
- local_only 溢出断言：调用方显式传 require_serving 时不再看租户级 ff_local_only
"""
from __future__ import annotations

import io
import struct
import zlib

import pytest

from infra import upload_gate
from infra.upload_gate import check_pdf, check_zip


# ── 构造样本 ──────────────────────────────────────────────────────────────

def _forged_zip(real_size: int, declared_size: int, flags: int = 0) -> bytes:
    """声明尺寸与真实尺寸不符的 zip：本地头 + 中央目录都写 declared_size，数据流实为 real_size。
    只信 header 的检查器会把它当成 declared_size 字节的小文件。"""
    data = b"0" * real_size
    comp = zlib.compressobj(9, zlib.DEFLATED, -15)
    cdata = comp.compress(data) + comp.flush()
    name = b"bomb.txt"
    crc = zlib.crc32(data) & 0xFFFFFFFF
    # 本地文件头：签名 + 定长 26 字节 + 文件名（压缩/未压缩尺寸均写伪造值）
    lfh = struct.pack("<4s5H3I2H", b"PK\x03\x04", 20, flags, 8, 0, 0x21, crc, declared_size, declared_size,
                      len(name), 0) + name
    # 中央目录项：签名 + 定长 46 字节 + 文件名
    cdh = struct.pack("<4s6H3I5H2I", b"PK\x01\x02", 20, 20, flags, 8, 0, 0x21, crc, declared_size,
                      declared_size, len(name), 0, 0, 0, 0, 0, 0) + name
    eocd = struct.pack("<4s4H2IH", b"PK\x05\x06", 0, 0, 1, 1, len(cdh), len(lfh) + len(cdata), 0)
    return lfh + cdata + cdh + eocd


def _pdf_with_objstm() -> bytes:
    """PDF 1.5：Catalog（含 /OpenAction）与 JavaScript 动作字典都放进 Flate 压缩的对象流（ObjStm），
    原始字节里不出现 /OpenAction、/JS、/JavaScript 任何明文。"""
    objs = [
        (1, b"<< /Type /Catalog /Pages 2 0 R /OpenAction 4 0 R >>"),
        (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
        (4, b"<< /S /JavaScript /JS (app.alert\\(1\\)) >>"),
    ]
    header = b""
    body = b""
    for num, data in objs:
        header += f"{num} {len(body)} ".encode()
        body += data + b"\n"
    stm = zlib.compress(header + body)

    out = io.BytesIO()
    out.write(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
    off: dict[int, int] = {}
    off[3] = out.tell()
    out.write(b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 7 0 R >>\nendobj\n")
    off[7] = out.tell()
    out.write(b"7 0 obj\n<< /Length 0 >>\nstream\n\nendstream\nendobj\n")
    off[5] = out.tell()
    out.write(f"5 0 obj\n<< /Type /ObjStm /N {len(objs)} /First {len(header)} /Length {len(stm)} "
              f"/Filter /FlateDecode >>\nstream\n".encode())
    out.write(stm)
    out.write(b"\nendstream\nendobj\n")
    # 交叉引用流：0 空闲；1/2/4 在对象流 5 的第 0/1/2 项；3/5/6/7 为常规偏移（6 = 本流，稍后回填）
    xref_off = out.tell()
    off[6] = xref_off
    rows = b""
    for num in range(8):
        if num in (1, 2, 4):
            rows += struct.pack(">BIH", 2, 5, (1, 2, 4).index(num))
        elif num == 0:
            rows += struct.pack(">BIH", 0, 0, 65535)
        else:
            rows += struct.pack(">BIH", 1, off[num], 0)
    xdata = zlib.compress(rows)
    out.write(f"6 0 obj\n<< /Type /XRef /Size 8 /W [1 4 2] /Root 1 0 R /Length {len(xdata)} "
              f"/Filter /FlateDecode >>\nstream\n".encode())
    out.write(xdata)
    out.write(b"\nendstream\nendobj\n")
    out.write(f"startxref\n{xref_off}\n%%EOF\n".encode())
    return out.getvalue()


# ── ZIP 闸 ────────────────────────────────────────────────────────────────

def test_zip_forged_header_rejected(monkeypatch):
    """声明 1000 字节、实为 2MB 的 zip：只信 header 时条目数/解压量/压缩比三项全部通过。"""
    raw = _forged_zip(real_size=2 * 1024 * 1024, declared_size=1000)
    monkeypatch.setattr(upload_gate, "ZIP_MAX_UNCOMPRESSED", 1024 * 1024)
    issues = check_zip(raw)
    assert issues, "伪造 header 的解压炸弹必须被 ZIP 闸拒绝（实际解压量超过上限）"
    assert any("解压" in x or "不符" in x for x in issues)


def test_zip_forged_ratio_rejected(monkeypatch):
    """声明尺寸把压缩比压到阈值以下（实为 >2000:1）：按真实流量新计算压缩比。"""
    raw = _forged_zip(real_size=3 * 1024 * 1024, declared_size=500_000)
    issues = check_zip(raw)
    assert any("压缩比" in x or "不符" in x for x in issues), issues


def test_zip_entry_path_traversal_rejected():
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../../etc/passwd", "x")
        zf.writestr("ok.txt", "y")
    issues = check_zip(buf.getvalue())
    assert any("路径穿越" in x for x in issues), issues


def test_zip_honest_archive_passes():
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("docs/a.txt", "正常内容" * 50)
        zf.writestr("docs/b.bin", bytes(range(256)) * 40)
    assert check_zip(buf.getvalue()) == []


def test_zip_encrypted_entry_rejected():
    """加密条目的解压量无法核验（无法扫描结构）→ 拒，不放行未过闸的压缩包。"""
    issues = check_zip(_forged_zip(real_size=4096, declared_size=4096, flags=0x0001))
    assert any("加密" in x for x in issues), issues


# ── PDF 闸 ────────────────────────────────────────────────────────────────

def test_pdf_object_stream_active_content_detected():
    raw = _pdf_with_objstm()
    # 前提自检：原始字节里确实没有明文危险对象（否则用例不构成「绕过」）
    for token in (b"/OpenAction", b"/JavaScript", b"/JS"):
        assert token not in raw
    issues = check_pdf(raw)
    assert issues and any("OpenAction" in x or "JavaScript" in x for x in issues), issues


def test_pdf_name_hex_escape_detected():
    raw = b"%PDF-1.4\n1 0 obj\n<</Type/Catalog/Open#41ction<</S/J#61vaScript/J#53(a)>>>>\nendobj\n%%EOF"
    issues = check_pdf(raw)
    assert issues, "名字对象 #xx 转义的 OpenAction/JavaScript 必须被识别"


def test_pdf_plain_document_not_flagged():
    """无动作的普通 PDF 不误伤（含 /Pages /Page /Contents 等正常名字对象）。"""
    raw = (b"%PDF-1.4\n1 0 obj\n<</Type/Catalog/Pages 2 0 R>>\nendobj\n"
           b"2 0 obj\n<</Type/Pages/Kids[3 0 R]/Count 1>>\nendobj\n"
           b"3 0 obj\n<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>\nendobj\n%%EOF")
    assert check_pdf(raw) == []


# ── local_only 溢出断言〔D44〕 ─────────────────────────────────────────────

def test_gateway_local_only_tenant_cannot_be_relaxed_by_explicit_param(monkeypatch):
    """仅本地租户 × 调用方误传 require_serving=cloud × 云端点：必须在发起 HTTP 前被拒。

    修复前 `_required_serving` 见显式参数即返回、不再看租户级 ff_local_only——仅本地租户的
    文本会被直接外发云端（〔D44〕合规级错误）。"""
    import asyncio

    import infra.llm_gateway as gw
    from infra.llm_gateway import ContractError

    async def resolver(tenant_id, key):
        return key == "ff_local_only" and tenant_id == 7

    monkeypatch.setattr(gw, "_flag_resolver", resolver)
    monkeypatch.setattr(gw, "_load_endpoints", lambda: [
        {"endpoint_id": "ep_cloud_test", "kind": "prod", "serving": "cloud", "status": "active",
         "model": "m", "base_url": "http://127.0.0.1:9/v1"},
    ])
    gw._pool_lock = None
    gw._pool_sem.clear()
    sent: list[dict] = []

    async def spy_call(**kw):
        sent.append(kw)
        return gw.LlmResult(content="ok", run_id=1, endpoint_id=kw["endpoint_id"], model="m",
                            tokens_in=0, tokens_out=0, latency_ms=1)

    monkeypatch.setattr(gw, "_chat_call", spy_call)

    async def run():
        await gw.chat_completion(tenant_id=7, endpoint_id="ep_cloud_test", system="s", user_content="u",
                                 require_serving="cloud")

    with pytest.raises(ContractError, match="local_only 溢出断言"):
        asyncio.run(run())
    assert sent == [], "断言必须在发起 HTTP 前拦截——不得有任何外发"


def test_gateway_explicit_param_still_tightens_for_normal_tenant(monkeypatch):
    """非仅本地租户：显式 require_serving 仍然生效（只会更严，不会放宽）。"""
    import asyncio

    import infra.llm_gateway as gw
    from infra.llm_gateway import ContractError

    async def resolver(tenant_id, key):
        return False

    monkeypatch.setattr(gw, "_flag_resolver", resolver)

    async def required(tenant_id, explicit):
        return await gw._required_serving(tenant_id, explicit)

    assert asyncio.run(required(8, None)) is None
    assert asyncio.run(required(8, "local")) == "local"


# ── 病毒库 24h 时效（TECH §1.2ter） ───────────────────────────────────────

class _FakeClamd:
    """伪 clamd 连接：只应答 VERSION（不真正扫描）。"""

    def __init__(self, payload: bytes):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def sendall(self, data):
        return None

    def settimeout(self, t):
        return None

    def recv(self, n):
        p, self.payload = self.payload, b""
        return p


def _clamd_says(monkeypatch, built) -> None:
    from datetime import UTC, datetime
    from infra import upload_gate as g

    g._db_stale_cache = None
    monkeypatch.setenv("NOVA_CLAMAV_ADDR", "clamav:3310")
    text = built.strftime("%a %b %d %H:%M:%S %Y").encode() if built is not None else b""
    monkeypatch.setattr(g.socket, "create_connection",
                        lambda addr, timeout=None: _FakeClamd(b"ClamAV 1.4.7/28188/" + text + b"\x00"))


def test_clamav_db_stale_reported_by_version_not_file_mtime(monkeypatch):
    """病毒库时效取 clamd VERSION 第三段。按库文件 mtime 判断在 compose 拓扑下恒为 False——
    /var/lib/clamav 卷只挂在 clamav 容器，api / file-worker 里该路径不存在。"""
    from datetime import UTC, datetime, timedelta

    from infra import upload_gate as g

    now = datetime.now(UTC)
    _clamd_says(monkeypatch, now)
    assert g.clamav_db_stale() is False, "当天构建的库不应告警"
    _clamd_says(monkeypatch, now - timedelta(days=5))
    assert g.clamav_db_stale() is True, "5 天未更新必须告警（修复前恒为 False）"
    _clamd_says(monkeypatch, None)
    assert g.clamav_db_stale() is None, "应答不可解析 → 无法判定（None），不冒充「新鲜」"
    monkeypatch.delenv("NOVA_CLAMAV_ADDR")
    g._db_stale_cache = None
    assert g.clamav_db_stale() is None, "未配置 clamd → 无法判定"


def test_run_gate_flags_stale_virus_db_on_clean_scan(monkeypatch):
    """扫描通过但库已过期：GateResult.detail 带 virus_db_stale（巡检/告警口径）。"""
    from datetime import UTC, datetime, timedelta

    from infra import upload_gate as g

    _clamd_says(monkeypatch, datetime.now(UTC) - timedelta(days=3))
    monkeypatch.setattr(g, "clamav_scan", lambda raw: ("clean", "clamd OK"))
    res = g.run_gate("doc.pdf", "application/pdf", b"%PDF-1.4 ok", "tender")
    assert res.decision == "allow" and res.scan_status == "clean"
    assert res.detail.get("virus_db_stale") is True


# ── ClamAV 同步闸线协议 ───────────────────────────────────────────────────

def _fake_clamd(monkeypatch, reply: bytes, seen: dict):
    """本地伪 clamd：记录收到的命令字节与流总字节数，按 reply 应答。"""
    import socket
    import threading

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def _read_exact(conn, n):
        buf = b""
        while len(buf) < n:
            part = conn.recv(n - len(buf))
            if not part:
                break
            buf += part
        return buf

    def serve():
        conn, _ = srv.accept()
        seen["cmd"] = _read_exact(conn, len(b"zINSTREAM\x00"))  # 10 字节：z + INSTREAM(8) + NUL
        total = 0
        while True:
            hdr = _read_exact(conn, 4)
            if len(hdr) < 4:
                break
            (n,) = struct.unpack("!I", hdr)
            if n == 0:
                break
            _read_exact(conn, n)
            total += n
        seen["bytes"] = total
        conn.sendall(reply)
        conn.close()
        srv.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    monkeypatch.setenv("NOVA_CLAMAV_ADDR", f"127.0.0.1:{srv.getsockname()[1]}")
    return t


def test_clamav_scan_wire_protocol_clean(monkeypatch):
    """命令必须是 zINSTREAM\0（z 前缀 + NUL 结尾 + 大写），应答 stream: OK 判 clean。
    此前发 zinSTREAM\n → clamd 回 UNKNOWN COMMAND，且 startswith("OK") 永不成立：配上 clamd 的
    enforce 部署会拒掉所有上传。"""
    from infra.upload_gate import clamav_scan

    seen: dict = {}
    t = _fake_clamd(monkeypatch, b"stream: OK\x00", seen)
    payload = b"A" * (3 * 1024 * 1024 + 17)  # 跨多个 64KB 块
    assert clamav_scan(payload) == ("clean", "clamd OK")
    t.join(5)
    assert seen["cmd"] == b"zINSTREAM\x00"
    assert seen["bytes"] == len(payload)


def test_clamav_scan_wire_protocol_infected(monkeypatch):
    from infra.upload_gate import clamav_scan

    seen: dict = {}
    t = _fake_clamd(monkeypatch, b"stream: Eicar-Test-Signature FOUND\x00", seen)
    assert clamav_scan(b"X5O!...") == ("infected", "Eicar-Test-Signature")
    t.join(5)
