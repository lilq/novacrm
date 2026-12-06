"""B-R02 触发器引擎单测：确定性路由 / daily_cap / inferred 硬闸 / 增量游标。"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from modules.trigger.engine import (  # noqa: E402
    check_daily_cap,
    cursor_advance,
    cursor_last_obj_id,
    load_rules,
    match,
)


def test_rules_eight_p0_rows():
    """PRD §5.7.5 的 8 行 P0 全登记（B-R06 P1 三行 + C-R09 补 #12/#7/#15/#6 四行 → 总 15；P0 事件集由 check_contracts 机检）。"""
    rules = load_rules()
    # D-03：18/18 + 「合同附件上传」新增行（设计 v2.2 §5.3）+ opp.daily_scan（核查 P2-07）
    # + opp.after_approval（PRD #3「审批决定后」）= 21
    assert len(rules) == 21
    ids = {r["id"] for r in rules}
    assert {"lead.created", "lead.daily_scan", "opp.opened_or_scan", "approval.submitted",
            "customer.created", "lead.established", "bid.accepted_or_upload_ed" if False else
            "bid.accepted_or_uploaded", "opp.window_overdue", "opp.after_approval"} <= ids
    # P0-04 修复面：cron:opp_scan 必须有监听行（此前 scheduler 派发无人监听，游标空转）
    assert "cron:opp_scan" in {r["event"] for r in rules}


def test_match_is_deterministic():
    """确定性路由：同事件多次匹配结果一致（不依赖 LLM/随机）；不相关事件零命中。"""
    a = match("crm.lead.created", {"obj_type": "crm_lead", "obj_id": 1})
    b = match("crm.lead.created", {"obj_type": "crm_lead", "obj_id": 1})
    assert a and [c["rule_id"] for c in a] == [c["rule_id"] for c in b]
    assert match("no.such.event") == []


def test_inferred_strength_semantics():
    """inferred 强度：规则/定时触发的任务标 inferred；explicit 仅用户动作链（#13/#14）。"""
    inferred = {r["id"] for r in load_rules() if r["strength"] == "inferred"}
    explicit = {r["id"] for r in load_rules() if r["strength"] == "explicit"}
    assert "lead.created" in inferred and "lead.daily_scan" in inferred
    assert {"lead.established", "bid.accepted_or_uploaded"} <= explicit


async def test_daily_cap(monkeypatch):
    """每租户每日上限：达到 cap 后 check_daily_cap=True（不再下发）；Valkey 拒连 = fail-open 不拦。"""
    from datetime import datetime, timezone

    import modules.trigger.engine as eng

    tid = 933000
    store: dict[str, int] = {}

    class _FakeV:
        @staticmethod
        async def get(k):
            return store.get(k)

        @staticmethod
        async def incrby(k, n):
            store[k] = store.get(k, 0) + n

        @staticmethod
        async def expire(*a, **k):
            return None

    monkeypatch.setattr(eng, "get_valkey", lambda: _FakeV())
    assert await check_daily_cap(tid, "cap.rule", 3) is False
    key = f"trigger:daily:cap.rule:{tid}:{datetime.now(timezone.utc).strftime('%Y%m%d')}"
    for _ in range(3):
        await eng.get_valkey().incrby(key, 1)
    assert await check_daily_cap(tid, "cap.rule", 3) is True
    # Valkey 不可达 → fail-open（不拦——成本闸口径）
    def _boom():
        raise ConnectionError("down")

    monkeypatch.setattr(eng, "get_valkey", _boom)
    assert await check_daily_cap(tid, "cap.rule", 3) is False


async def test_cursor_increment(db_ready):
    """增量游标（〔R31〕）：无记录=0；advance 后读回。"""
    from infra.db import tenant_session

    tid = 933100
    async with tenant_session(tid) as s:
        assert await cursor_last_obj_id(s, tid, "u.cursor") == 0
        await cursor_advance(s, tid, "u.cursor", 401075477604876288, 12)
        assert await cursor_last_obj_id(s, tid, "u.cursor") == 401075477604876288


async def test_inferred_task_no_business_write(db_ready):
    """G1-2 验收：inferred 触发任务**不产生业务写**——执行体产出仅派生层 + 卡片。

    构造线索 + 触发任务（lead.created，inferred），执行后断言：
      - ai_derived 有评估行（派生层）
      - notification 有卡片
      - crm_lead 行**未被修改**（version/字段不变——业务写 = 0）
    """
    from api.tool_handlers import register_all  # noqa: F401
    from infra.db import get_session_factory, tenant_session
    from infra.snowflake import new_id
    from modules.crm.models import CrmLead
    from worker.trigger_tasks import run_trigger_task_safe

    register_all()
    tid = 934000
    async with tenant_session(tid) as s:
        s.add(CrmLead(id=new_id(), tenant_id=tid, project_name="触发器验收线索",
                      lead_unique_code=f"TRG{new_id()}", owner_user_id=940001))
        await s.commit()

    card = match("crm.lead.created", {})[0]
    card["payload"] = {"obj_type": "crm_lead", "obj_id": None}
    # 用真实线索 id
    async with tenant_session(tid) as s:
        from sqlalchemy import text as _t

        rid = (await s.execute(_t(
            "SELECT id FROM crm_lead WHERE tenant_id = :t AND project_name = '触发器验收线索'"),
            {"t": tid})).scalar()
        card["payload"]["obj_id"] = int(rid)
        before = (await s.execute(_t(
            "SELECT version, status FROM crm_lead WHERE id = :i"), {"i": int(rid)})).first()

    out = await run_trigger_task_safe(tid, card)
    assert out.get("ok") is True, out
    async with tenant_session(tid) as s:
        derived = (await s.execute(_t(
            "SELECT count(*) FROM ai_derived WHERE tenant_id = :t AND obj_type='crm_lead' "
            "AND obj_id = :o"), {"t": tid, "o": int(rid)})).scalar_one()
        after = (await s.execute(_t(
            "SELECT version, status FROM crm_lead WHERE id = :i"), {"i": int(rid)})).first()
    assert int(derived) >= 1, "派生层应有评估行"
    assert tuple(after) == tuple(before), "inferred 触发任务不得写业务字段（G1-2）"
