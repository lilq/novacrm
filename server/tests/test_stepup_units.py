"""EV8 逐笔授权单测（码哈希/码归一化/原子 consume SQL 语义/绑定与过期）。"""
import hashlib
from types import SimpleNamespace

import pytest

from ai.stepup import CODE_TTL_S, StepupError, _code_hash, _normalize_code

# ── 纯函数 ────────────────────────────────────────────────────────────────

def test_code_hash_binds_challenge():
    """码哈希绑定 challenge——同一码配不同 challenge 哈希不同（防跨单重放）。"""
    h1 = _code_hash("AB12CD34", "chal-1")
    h2 = _code_hash("AB12CD34", "chal-2")
    assert h1 != h2 and len(h1) == 64


def test_normalize_code_strips_noise():
    assert _normalize_code("ab-12 cd/34") == "AB12CD34"
    assert _normalize_code(None) == ""
    assert _normalize_code("AB12CD34") == "AB12CD34"


def test_code_ttl_is_short():
    assert CODE_TTL_S <= 600


# ── consume 的 SQL 原子性（文本 SQL 语义抽测：条件 UPDATE 行数判定） ────────

def _fake_result(rowcount: int):
    return SimpleNamespace(rowcount=rowcount, mappings=lambda: SimpleNamespace(
        first=lambda: None))


def test_consume_rejects_when_no_live_grant():
    """无有效授权（未签发/过期/已消费）→ fail-closed（不区分原因防枚举）。"""
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    from ai import stepup

    session = MagicMock()
    session.execute = AsyncMock(return_value=SimpleNamespace(
        mappings=lambda: SimpleNamespace(first=lambda: None)))
    with pytest.raises(StepupError) as ei:
        asyncio.run(stepup.consume_grant(
            session, tenant_id=1, target_type="plan", target_id="9", code="AB12CD34",
            consumed_by="u1"))
    assert ei.value.code == "STEPUP.NO_GRANT"


def test_consume_rejects_on_code_mismatch_rowcount():
    """challenge 命中但码哈希不匹配（rowcount=0）→ 拒绝，且 UPDATE 条件保证不误消费。"""
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    from ai import stepup

    session = MagicMock()
    session.execute = AsyncMock(side_effect=[
        SimpleNamespace(mappings=lambda: SimpleNamespace(
            first=lambda: {"id": 7, "challenge": "chal-1"})),   # SELECT 有效 grant
        SimpleNamespace(rowcount=0),                             # 条件 UPDATE 未命中
    ])
    with pytest.raises(StepupError) as ei:
        asyncio.run(stepup.consume_grant(
            session, tenant_id=1, target_type="plan", target_id="9", code="WRONGCOD",
            consumed_by="u1"))
    assert ei.value.code == "STEPUP.CODE_MISMATCH"


def test_consume_updates_row_when_matched():
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    from ai import stepup

    session = MagicMock()
    session.execute = AsyncMock(side_effect=[
        SimpleNamespace(mappings=lambda: SimpleNamespace(
            first=lambda: {"id": 7, "challenge": "chal-1"})),
        SimpleNamespace(rowcount=1),
    ])
    asyncio.run(stepup.consume_grant(
        session, tenant_id=1, target_type="plan", target_id="9", code="AB12CD34",
        consumed_by="u1"))
    assert session.execute.await_count == 2


def test_issue_challenge_rejects_unknown_target():
    import asyncio
    from unittest.mock import MagicMock

    from ai.stepup import issue_challenge

    with pytest.raises(StepupError) as ei:
        asyncio.run(issue_challenge(MagicMock(), tenant_id=1, target_type="hack",
                                    target_id="1", created_by="u"))
    assert ei.value.code == "STEPUP.TARGET"


def test_issue_challenge_rejects_empty_target_id():
    import asyncio
    from unittest.mock import MagicMock

    from ai.stepup import issue_challenge

    with pytest.raises(StepupError) as ei:
        asyncio.run(issue_challenge(MagicMock(), tenant_id=1, target_type="plan",
                                    target_id="  ", created_by="u"))
    assert ei.value.code == "STEPUP.TARGET"


def test_grant_model_shape():
    from ai.stepup import AiStepupGrant

    row = AiStepupGrant(id=1, tenant_id=1, target_type="plan", target_id="9",
                        challenge="c" * 32, code_hash="a" * 64, created_by="u1")
    assert AiStepupGrant.__tablename__ == "ai_stepup_grant"
    assert row.challenge == "c" * 32
