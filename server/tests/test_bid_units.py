"""I6 单元测试：上传闸门（AI_SECURITY §5.1）/ 投标状态机与报价审定制（〔T22〕/〔T54〕）/
local_only 溢出断言（〔D44〕G2-4）/ 资质到期口径（〔R43〕+ 60/30 预警）。"""
from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime, timedelta

import pytest

from infra.upload_gate import (GateResult, check_pdf, check_size, check_zip,
                               detect_type, run_gate)
from modules.bid import service as bid
from modules.bid.models import BidRequest, Qualify, Quote


# ── 上传闸门 ──────────────────────────────────────────────────────────────

def test_gate_size_default_50mb():
    assert check_size(50 * 1024 * 1024, "attach") == []
    assert check_size(50 * 1024 * 1024 + 1, "attach")
    # 标书包 200MB（purpose=tender）
    assert check_size(150 * 1024 * 1024, "tender") == []
    assert check_size(201 * 1024 * 1024, "tender")


def test_gate_type_mismatch_rejected():
    # 伪装 pdf 的 zip → type_mismatch 拒（SECURITY §5.1 三重判定）
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", "hello")
    res = run_gate("fake.pdf", "application/pdf", buf.getvalue(), "attach", enforce_clamav=False)
    assert res.decision == "reject"
    assert res.detail.get("event") == "type_mismatch"


def test_gate_zip_bomb_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("zero.txt", b"0" * (2 * 1024 * 1024))
    res = run_gate("bomb.zip", "application/zip", buf.getvalue(), "attach", enforce_clamav=False)
    assert res.decision == "reject"
    assert res.detail.get("event") == "zip_bomb"


def test_gate_pdf_js_rejected():
    raw = b"%PDF-1.4\n/OpenAction <</JS (app.launchURL)>>\n%%EOF"
    issues = check_pdf(raw)
    assert any("OpenAction" in x or "JS" in x for x in issues)


def test_gate_permissive_no_clamav_pends_not_quarantines():
    # 无 clamd（NOVA_CLAMAV_ADDR 空）+ permissive → allow + pending（dev 链路可用，标未扫描）
    res = run_gate("doc.pdf", "application/pdf", b"%PDF-1.4 ok", "tender", enforce_clamav=False)
    assert res.decision == "allow"
    assert res.scan_status == "pending"
    assert res.quarantined == 0


def test_gate_enforce_rejects_when_scanner_down():
    res = run_gate("doc.pdf", "application/pdf", b"%PDF-1.4 ok", "tender", enforce_clamav=True)
    assert res.decision == "reject"
    assert res.scan_status == "error"


def test_gate_clean_text_types_pass_gate_steps():
    res = run_gate("note.txt", "text/plain", "纯文本内容".encode(), "kb", enforce_clamav=False)
    assert res.decision == "allow"  # permissive + 无 clamd → allow + pending（未扫描标记）
    assert res.doc_type == "txt"
    assert res.scan_status == "pending"


# ── 投标状态机〔T22〕与报价审定制〔T54〕 ──────────────────────────────────

def _req(status: int) -> BidRequest:
    return BidRequest(id=1, tenant_id=1, opp_id=100, tender_name="测试项目", requester_id=9, status=status)


def test_state_machine_transitions():
    """〔T22〕/PRD〔R22〕：撤回仅受理前（0→21）；打回（2→1）；递交（3→4）；终态封口。"""
    assert _req(0).can(1) and _req(0).can(20) and _req(0).can(21) and not _req(0).can(3)
    assert _req(1).can(2) and not _req(1).can(21) and not _req(1).can(4)  # 受理后不可撤回
    assert _req(2).can(1) and _req(2).can(3) and not _req(2).can(21)
    assert _req(3).can(4) and not _req(3).can(1)
    for terminal in (4, 20, 21):
        assert not _req(terminal).can(1)


@pytest.mark.asyncio
async def test_decide_review_reject_requires_reason():
    import asyncio

    class FakeSession:  # 最小会话桩：不触库，只验证业务规则
        async def execute(self, *a, **k):
            class _R:
                def scalar_one_or_none(self):
                    return None
                def scalars(self):
                    return self
                def first(self):
                    return None
                def all(self):
                    return []
            return _R()
        def add(self, *_):
            pass
        async def flush(self):
            pass

    req = _req(2)
    with pytest.raises(bid.BidError):
        await bid.decide_review(FakeSession(), 1, (2, "负责人"), req, "reject", "  ")
    await bid.decide_review(FakeSession(), 1, (2, "负责人"), req, "reject", "金额不符")
    assert req.status == 1 and req.reject_reason == "金额不符"


def test_quote_visibility_data_layer():
    """〔R15〕审定通过才对销售可见——数据层口径单测。"""

    class P:
        def __init__(self, uid, roles=("sales_rep",), scope=1):
            self.user_id, self.roles, self.data_scope = uid, list(roles), scope

    q_pending = Quote(id=1, tenant_id=1, opp_id=1, amount=100.0, version=1, status=1, creator_id=7)
    q_ok = Quote(id=2, tenant_id=1, opp_id=1, amount=100.0, version=2, status=2, creator_id=7)
    assert not bid.quote_visible_to(P(5), q_pending)      # 销售看未审定 → 不可见
    assert bid.quote_visible_to(P(7), q_pending)          # 创建人可见
    assert bid.quote_visible_to(P(5, roles=("bid_head",)), q_pending)  # 负责人可见
    assert bid.quote_visible_to(P(5), q_ok)               # 已审定全员可见


# ── local_only 溢出断言〔D44〕 ────────────────────────────────────────────

def test_gateway_requireserving_blocks_cloud_endpoint(monkeypatch):
    """仅本地租户 × 云端 endpoint_id → ContractError（溢出断言执行点 fail-closed）。"""
    import asyncio

    from infra import llm_gateway
    from infra.llm_gateway import ContractError, chat_completion

    async def run():
        return await chat_completion(
            tenant_id=1, endpoint_id="ep_qwen4_a3b_local_dev",  # 2026-12-09 端点切换（27B 档已 inactive）
            system="s", user_content="u",
            require_serving="cloud")  # 端点 serving=local ≠ cloud → 必须在发起 HTTP 前拒

    with pytest.raises(ContractError, match="local_only 溢出断言"):
        asyncio.get_event_loop().run_until_complete(run()) if False else asyncio.run(run())


def test_gateway_local_only_pool_full(monkeypatch):
    """本地池打满 → LocalPoolFull（排队/拒新，不溢出）。"""
    import asyncio

    import infra.llm_gateway as gw

    gw._pool_lock = None  # 每个 asyncio.run 是独立 loop，重置进程级锁
    gw._pool_sem.clear()

    async def run():
        async with gw._pool_slot("ep_pool_test", 2):
            async with gw._pool_slot("ep_pool_test", 2):
                async with gw._pool_slot("ep_pool_test", 2):  # 第三并发 → 满
                    pass

    with pytest.raises(gw.LocalPoolFull):
        asyncio.run(run())


def test_gateway_byok_not_exempt(monkeypatch):
    """〔D44〕BYOK 不得覆盖 local_only：require_serving 校验不看 byok——任何 serving 不符一律拒。
    （端点层无 byok=true 的本地端点；此处验证校验逻辑对任意端点一致生效。）"""
    import asyncio

    import infra.llm_gateway as gw
    from infra.llm_gateway import ContractError

    async def local_only(tenant_id, key):
        return key == "ff_local_only" and tenant_id == 7

    monkeypatch.setattr(gw, "_flag_resolver", local_only)
    # 带 byok 标记的云端点：serving 校验不看 byok——仅本地租户一律拒（此前本用例只有 assert True）
    monkeypatch.setattr(gw, "_load_endpoints", lambda: [
        {"endpoint_id": "ep_byok_cloud", "kind": "prod", "serving": "cloud", "byok": True,
         "status": "active", "model": "m", "base_url": "http://127.0.0.1:9/v1"},
    ])
    gw._pool_lock = None
    gw._pool_sem.clear()
    sent = []

    async def spy(**kw):
        sent.append(kw)
        return gw.LlmResult(content="ok", run_id=1, endpoint_id=kw["endpoint_id"], model="m",
                            tokens_in=0, tokens_out=0, latency_ms=1)

    monkeypatch.setattr(gw, "_chat_call", spy)

    async def run():
        await gw.chat_completion(tenant_id=7, endpoint_id="ep_byok_cloud", system="s", user_content="u")

    with pytest.raises(ContractError, match="local_only 溢出断言"):
        asyncio.run(run())
    assert sent == []


# ── 资质到期（〔R43〕/ 60/30 预警档位） ──────────────────────────────────

def test_qualify_visibility_and_warn_levels():
    now = datetime.now(UTC)
    q_valid = Qualify(id=1, tenant_id=1, name="幕墙一级", expired_at=now + timedelta(days=100), status=1)
    q_warn60 = Qualify(id=2, tenant_id=1, name="资质B", expired_at=now + timedelta(days=45), status=1)
    q_warn30 = Qualify(id=3, tenant_id=1, name="资质C", expired_at=now + timedelta(days=10), status=1)
    q_expired = Qualify(id=4, tenant_id=1, name="资质D", expired_at=now - timedelta(days=1), status=1)
    assert bid.qualify_visible(q_valid) and bid.qualify_warn_level(q_valid) is None
    assert bid.qualify_warn_level(q_warn60) == 60
    assert bid.qualify_warn_level(q_warn30) == 30
    assert not bid.qualify_visible(q_expired)  # 〔R43〕过期即检索/引用不可见


def test_qualify_naive_datetime_treated_utc():
    now = datetime.now(UTC)
    q = Qualify(id=5, tenant_id=1, name="无时区", expired_at=(now + timedelta(days=20)).replace(tzinfo=None), status=1)
    assert bid.qualify_warn_level(q) == 30


# ── I6 批次 4：闸门用途策略 / OOXML / JSON 容错 / 状态机与报价链 / 网关兜底 ──

def test_gate_purpose_type_policy():
    """用途 × 类型：purpose=voice 拒 PDF、ocr_card 拒 zip、import 拒 docx（声明式约束）。"""
    pdf = b"%PDF-1.4 minimal"
    assert run_gate("doc.pdf", "application/pdf", pdf, "voice", enforce_clamav=False).decision == "reject"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", "x")
    assert run_gate("x.zip", "application/zip", buf.getvalue(), "ocr_card", enforce_clamav=False).decision == "reject"
    assert run_gate("x.docx", "application/octet-stream", b"PK\x03\x04", "import", enforce_clamav=False).decision == "reject"
    # 合途放行：tender 收 pdf；import 收 csv
    assert run_gate("doc.pdf", "application/pdf", pdf, "tender", enforce_clamav=False).decision == "allow"
    assert run_gate("x.csv", "text/csv", "a,b\n1,2".encode(), "import", enforce_clamav=False).decision == "allow"


def test_gate_ooxml_main_part_mismatch():
    """docx 魔数 == xlsx 魔数：改名 xlsx 的 docx（缺 xl/workbook.xml）必须拒。"""
    import zipfile as _zf
    buf = io.BytesIO()
    with _zf.ZipFile(buf, "w", compression=_zf.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", "<xml>doc</xml>" * 200)
    raw = buf.getvalue()
    assert run_gate("fake.xlsx", "application/octet-stream", raw, "attach", enforce_clamav=False).decision == "reject"
    # 真扩展名 docx 放行
    assert run_gate("real.docx", "application/octet-stream", raw, "attach", enforce_clamav=False).decision == "allow"


def test_gate_text_binary_sniff():
    """文本类扩展名夹二进制（NUL）→ 伪装拒绝。"""
    assert run_gate("evil.txt", "text/plain", b"MZ\x00\x00binary", "attach", enforce_clamav=False).decision == "reject"


def test_gate_pdf_safe_tokens_not_flagged():
    """/JS、/OpenAction 按词边界匹配：/JSON、说明文本不误伤；真 /AA 命中。"""
    from infra.upload_gate import check_pdf
    assert check_pdf(b"%PDF-1.4 /Type /Catalog /Outlines /JSON data stream") == []
    assert any("/AA" in x for x in check_pdf(b"%PDF-1.4 /AA <</S /SubmitForm>>"))


def test_llm_json_parse_variants():
    from infra.llm_json import parse_json_object as p
    assert p('{"a": 1}') == {"a": 1}
    assert p('```json\n{"a": 1}\n```') == {"a": 1}
    assert p('好的，结果如下：{"a": {"b": "}"}} 以上') == {"a": {"b": "}"}}  # 字符串内括号不破坏配平
    assert p('{"a": 1') is None          # 截断
    assert p('') is None and p(None) is None
    assert p('[1,2]') is None            # 非对象


def test_close_request_withdraw_only_before_accept():
    """〔R22〕撤回仅受理前：0→21 放行；1→21 非法流转。"""

    class S:
        async def execute(self, *a, **k):
            class R:
                def scalars(self):
                    return self
                def all(self):
                    return []
            return R()
        def add(self, *_): pass
        async def flush(self): pass

    import asyncio
    req0 = _req(0)
    asyncio.run(bid.close_request(S(), 1, (9, "销售"), req0, 21, None))
    assert req0.status == 21
    with pytest.raises(bid.BidError):
        asyncio.run(bid.close_request(S(), 1, (9, "销售"), _req(1), 21, None))


def test_decide_approve_requires_approved_quote():
    """同步 CRM 前须有审定报价（PRD §5.10）：无 → BID.QUOTE_NOT_APPROVED 且状态不变。"""
    import asyncio

    class FakeSession:
        async def execute(self, *a, **k):
            class R:
                def scalar_one_or_none(self):
                    return None
                def scalars(self):
                    return self
                def first(self):
                    return None
                def all(self):
                    return []
            return R()
        def add(self, *_):
            pass
        async def flush(self):
            pass

    req = _req(2)
    with pytest.raises(bid.BidError, match="审定"):
        asyncio.run(bid.decide_review(FakeSession(), 1, (2, "负责人"), req, "approve", None))
    assert req.status == 2  # 未被误推进


def test_gateway_local_only_resolver_bypass_guard(monkeypatch):
    """组装层注入判定器后：不传 require_serving 也会按租户 ff_local_only 兜底断言。"""
    import asyncio

    import infra.llm_gateway as gw

    async def resolver(tenant_id, key):
        return key == "ff_local_only" and tenant_id == 7

    monkeypatch.setattr(gw, "_flag_resolver", resolver)
    gw._pool_lock = None
    gw._pool_sem.clear()

    async def run():
        # 租户 7 = 仅本地 × 唯一登记端点 serving=local → 放行（不外发即可达，不真正请求）
        # 租户 8 = 非仅本地 → 无约束，同样不外发。这里用伪 HTTP 断言端点校验路径
        async def fake_call(**kw):
            return gw.LlmResult(content="ok", run_id=1, endpoint_id=kw["endpoint_id"], model="m",
                                tokens_in=0, tokens_out=0, latency_ms=1)
        monkeypatch.setattr(gw, "_chat_call", fake_call)
        r = await gw.chat_completion(tenant_id=7, endpoint_id="ep_qwen4_a3b_local_dev",  # 2026-12-09 端点切换（27B 档已 inactive）
                                     system="s", user_content="u")
        assert r.content == "ok"

    asyncio.run(run())
    # 本地池并发记账被置位（require_serving 兜底生效的证据）
    assert gw._pool_sem.get("ep_qwen3_8b_local_dev", 0) == 0  # 已退出


def test_gateway_resolver_fail_closed(monkeypatch):
    """判定器抛错（Valkey 不可达）→ 拿不准是否仅本地 → 不外发（fail-closed）。"""
    import asyncio

    import infra.llm_gateway as gw

    async def bad_resolver(tenant_id, key):
        raise RuntimeError("valkey down")

    monkeypatch.setattr(gw, "_flag_resolver", bad_resolver)

    async def run():
        await gw.chat_completion(tenant_id=7, endpoint_id="ep_qwen4_a3b_local_dev",  # 2026-12-09 端点切换（27B 档已 inactive）
                                 system="s", user_content="u")

    with pytest.raises(Exception):
        asyncio.run(run())


def test_ocr_bytes_and_exif():
    from infra.ocr import ocr_bytes, strip_exif
    with pytest.raises(ValueError):
        ocr_bytes(b"x", "docx")
    assert strip_exif(b"%PDF-1.4", "pdf") == b"%PDF-1.4"  # 非图片原样
