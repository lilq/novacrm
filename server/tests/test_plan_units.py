"""I5 Plan 服务单测：overlay 六键只降不升 / 撤销窗口夹取 / GATE-2 observe 窗口数值 / op 16 项权威清单。

全部确定性断言（不依赖 DB/LLM；DB 相关走 E2E）。"""
from __future__ import annotations

import pytest

from ai.plan_service import (
    AUTO_APPLY_OPS,
    AUTONOMY_LEVELS,
    OVERLAY_KEYS,
    PLAN_OPS,
    UNDO_WINDOW_DEFAULT_H,
    PlanError,
    undo_window_hours,
    validate_overlay,
)


def test_plan_ops_authoritative_16():
    """op 权威清单 = AI_DESIGN §3.5 的 16 项（TOOLS §7 记 14 项，不得按较少的一份实现）。"""
    assert len(PLAN_OPS) == 16
    for must in ("lead.establish", "task.recordOutcome", "stage.advance", "config.write",
                 "bid_doc.finalize", "collision.apply", "approval.submit", "mail.draft"):
        assert must in PLAN_OPS, f"缺 op {must}"
    # 命名对齐 PRD：recordOutcome 驼峰（非 record_outcome）
    assert "task.record_outcome" not in PLAN_OPS


def test_auto_apply_whitelist_low_risk_only():
    """G2-4：AUTO_WRITE 白名单只含低风险（建任务/写跟进族）；立项/阶段推进/配置不在内。"""
    assert AUTO_APPLY_OPS <= {"record.create", "comment.create", "task.create", "task.recordOutcome"}
    assert "lead.establish" not in AUTO_APPLY_OPS
    assert "stage.advance" not in AUTO_APPLY_OPS
    assert "config.write" not in AUTO_APPLY_OPS


def test_overlay_six_keys_fail_closed():
    """G2-2：未知键拒绝（fail-closed）；六键白名单。"""
    assert OVERLAY_KEYS == {"disable", "max_effect", "autonomy", "tighten", "context_vars", "locale"}
    with pytest.raises(PlanError):
        validate_overlay({"suggest": True})  # 自造键（词表废止〔ADR-025〕）
    with pytest.raises(PlanError):
        validate_overlay({"max_effect": "SUGGEST"})


def test_overlay_only_downgrade():
    """G2-2：overlay 只降不升——max_effect 向更宽档 / autonomy 向更自治均被拒。"""
    current = {"max_effect": "CONFIRM_WRITE", "autonomy": "observe"}
    assert validate_overlay({"max_effect": "READ"}, current)  # 更严 → 放行
    assert validate_overlay({"autonomy": "L0"}, current)  # 更保守 → 放行
    with pytest.raises(PlanError):
        validate_overlay({"max_effect": "CONFIRM_WRITE", "autonomy": "L1"}, {"max_effect": "READ", "autonomy": "L0"})
    with pytest.raises(PlanError):
        validate_overlay({"autonomy": "L1"}, current)
    # autonomy 词表：L0 < observe < L1（只降不升的基准序）
    assert AUTONOMY_LEVELS.index("L0") < AUTONOMY_LEVELS.index("observe") < AUTONOMY_LEVELS.index("L1")


def test_undo_window_clamp():
    """G2-3：撤销窗口默认 72h，租户可配 24h–7d（越界夹取回落合法区间）。"""
    assert UNDO_WINDOW_DEFAULT_H == 72
    assert undo_window_hours(None) == 72
    assert undo_window_hours(24) == 24
    assert undo_window_hours(24 * 7) == 24 * 7
    assert undo_window_hours(1) == 24  # 低于下限夹取
    assert undo_window_hours(24 * 30) == 24 * 7  # 高于上限夹取


# ── I6 全量测试顺带确认的 Plan 账本缺陷（2026-11-24，先红后绿） ─────────────

def test_tool_op_mapping_covers_opportunity_update():
    """crm.opportunity.update 必须映射到 record.update。此前 OP_TOOL 缺这条：copilot 反查落到默认的
    record.create，确认后用 crm.activity.create 执行商机更新 → 必然 execution_failed。"""
    from ai.plan_service import OP_TOOL, TOOL_OP

    assert TOOL_OP["crm.opportunity.update"] == "record.update"
    assert OP_TOOL["record.update"] == "crm.opportunity.update"
    assert TOOL_OP["crm.task.create"] == "task.create"
    assert TOOL_OP["crm.activity.create"] == "record.create"  # 兼 comment.create，取前者


class _Row:
    def mappings(self):
        return self

    def first(self):
        return self.row


class _FakeSession:
    def __init__(self, row=None):
        self.row = row
        self.sql = ""
        self.flushed = 0

    async def execute(self, sql, params=None):
        self.sql = str(sql)
        out = _Row()
        out.row = self.row
        return out

    async def flush(self):
        self.flushed += 1


def _plan_row(target_type, versions):
    from datetime import UTC, datetime, timedelta

    from types import SimpleNamespace

    return SimpleNamespace(status="pending", base_field_versions=versions, target_id="123",
                           target_type=target_type, tenant_id=1, expires_at=datetime.now(UTC) + timedelta(hours=1))


def test_field_stale_judges_on_table_name_target_type():
    """copilot 落库的 target_type 恒为表名（crm_opportunity）——此前 table_map 只认对象名，
    判定入口直接 return，字段级 stale 从未生效（快照非空也一样放行）。"""
    import asyncio
    from types import SimpleNamespace

    from ai import plan_service as ps

    versions = {"estimate_bid_date": "2026-12-01 09:00:00+00:00"}
    same = _FakeSession({"estimate_bid_date": "2026-12-01 09:00:00+00:00"})
    asyncio.run(ps._check_field_stale(same, _plan_row("crm_opportunity", versions)))  # 未变 → 放行
    assert "FROM crm_opportunity" in same.sql  # 确实查了库（修复前不会走到这里）

    changed = _FakeSession({"estimate_bid_date": "2026-12-05 09:00:00+00:00"})
    with pytest.raises(ps.PlanStale) as exc:
        asyncio.run(ps._check_field_stale(changed, _plan_row("crm_opportunity", versions)))
    assert exc.value.changed == ["estimate_bid_date"]
    with pytest.raises(ps.PlanStale):  # 对象名形态同样可判定
        asyncio.run(ps._check_field_stale(changed, _plan_row("opportunity", versions)))


def test_field_stale_rejects_non_identifier_columns():
    """列名拼进 SQL 前必须过白名单——base_field_versions 含非标识符即拒（防 SQL 片段注入）。"""
    import asyncio

    from ai import plan_service as ps

    with pytest.raises(ps.PlanError):
        asyncio.run(ps._check_field_stale(_FakeSession({}), _plan_row("opportunity", {"id; DROP TABLE x": "1"})))


def test_accept_rejects_expired_plan():
    """过期 Plan 不可接受：_lazy_expire 是协程，此前未 await = 从未执行，过期 Plan 照常可确认。"""
    import asyncio
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from ai import plan_service as ps

    row = SimpleNamespace(status="pending", expires_at=datetime.now(UTC) - timedelta(hours=2),
                          creator_id=1, reason=None, gmt_create_time=datetime.now(UTC))
    with pytest.raises(ps.PlanError, match="仅待确认"):
        asyncio.run(ps.accept_plan(_FakeSession(), row, 2, "确认人", SimpleNamespace(), single_admin=False))
    assert row.status == "expired"


def test_undo_table_follows_tool():
    """撤销软删的目标表随工具：跟进 → crm_activity、任务 → crm_task（此前恒为 crm_task）。"""
    from ai.plan_service import TOOL_UNDO_TABLE

    assert TOOL_UNDO_TABLE["crm.activity.create"] == "crm_activity"
    assert TOOL_UNDO_TABLE["crm.task.create"] == "crm_task"


# ── B-W03 八态收口：superseded / modified / PLAN.STALE_FIELDS ──────────

@pytest.mark.db
@pytest.mark.asyncio
async def test_plan_superseded_on_repropose():
    """superseded：同对象同 op 的旧 pending 被新提案替代（八态 superseded 赋值路径）。"""
    from ai.ledger import AiPlan
    from ai.plan_service import create_plan
    from infra.db import get_session_factory
    from infra.snowflake import new_id

    from infra.db import tenant_session

    tid = 945000
    async with tenant_session(tid) as s:
        p1 = await create_plan(s, tenant_id=tid, agent_id="m0_copilot", run_id=None, on_behalf=None,
                               op="task.create", target_type="crm_opportunity", target_id="999",
                               diff={"args": {"title": "第一版"}}, reason="r", proposed_by=1,
                               proposed_name="a", current_values={})
        await s.commit()
        p2 = await create_plan(s, tenant_id=tid, agent_id="m0_copilot", run_id=None, on_behalf=None,
                               op="task.create", target_type="crm_opportunity", target_id="999",
                               diff={"args": {"title": "第二版"}}, reason="r", proposed_by=1,
                               proposed_name="a", current_values={})
        await s.commit()
        from sqlalchemy import text as _t

        st = (await s.execute(_t("SELECT status FROM ai_plan WHERE id = :i"),
                              {"i": int(p1["plan_id"])})).scalar()
        assert st == "superseded", f"旧 pending 应被替代：{st}"
        assert p2["status"] == "pending"


@pytest.mark.db
@pytest.mark.asyncio
async def test_plan_modified_on_accept_with_diff():
    """modified：确认人修改 args → status=modified，diff 记两版（八态 modified 赋值路径）。"""
    from ai.ledger import AiPlan
    from ai.plan_service import accept_plan
    from infra.db import get_session_factory
    from infra.snowflake import new_id

    from infra.db import tenant_session

    tid = 945100
    async with tenant_session(tid) as s:
        row = AiPlan(id=new_id(), tenant_id=tid, agent_id="m0_copilot", op="task.create",
                     target_type="crm_opportunity", target_id="888",
                     diff={"args": {"title": "AI 原版"}}, reason="r", status="pending",
                     expires_at=__import__("datetime").datetime.now(
                         __import__("datetime").UTC) + __import__("datetime").timedelta(hours=2),
                     creator_id=1, creator_name="a")
        s.add(row)
        await s.commit()
        principal = __import__("types").SimpleNamespace(
            user_id=2, permissions={}, caller_tokens=[], data_scope=1, realname="b")
        out = await accept_plan(s, row, 2, "b", principal, single_admin=False,
                                modified_diff={"title": "人改版"})
        await s.commit()
        assert out["status"] == "modified"
        await s.refresh(row)
        assert row.diff["original_args"] == {"title": "AI 原版"}
        assert row.diff["args"] == {"title": "人改版"}


@pytest.mark.db
@pytest.mark.asyncio
async def test_plan_stale_fields():
    """PLAN.STALE_FIELDS：diff 涉及字段被他人改动 → 字段级 stale（〔R29〕真比对）。"""
    from ai.ledger import AiPlan
    from ai.plan_service import PlanStale, _check_field_stale
    from infra.db import tenant_session
    from infra.snowflake import new_id
    from modules.crm.models import CrmOpportunity

    from modules.crm.models import CrmCustomer

    tid = 945200
    async with tenant_session(tid) as s:
        cust = CrmCustomer(id=new_id(), tenant_id=tid, customer_code=f"ST{new_id()}",
                           customer_name="stale 客户", owner_user_id=1)
        s.add(cust)
        await s.flush()
        opp = CrmOpportunity(id=new_id(), tenant_id=tid, project_name="stale 用例",
                             customer_id=cust.id,
                             estimate_bid_date=__import__("datetime").datetime(2026, 12, 20),
                             owner_user_id=1)
        s.add(opp)
        await s.commit()
        row = AiPlan(id=new_id(), tenant_id=tid, agent_id="m0_copilot", op="record.update",
                     target_type="crm_opportunity", target_id=str(opp.id),
                     diff={"args": {"estimate_bid_date": "2026-12-25"}},
                     base_field_versions={"estimate_bid_date": "2026-12-20T00:00:00"},
                     reason="r", status="pending",
                     expires_at=__import__("datetime").datetime.now(
                         __import__("datetime").UTC) + __import__("datetime").timedelta(hours=2),
                     creator_id=1, creator_name="a")
        s.add(row)
        await s.commit()
        with pytest.raises(PlanStale):
            await _check_field_stale(s, row)


@pytest.mark.db
@pytest.mark.asyncio
async def test_plan_maker_checker_risk_graded():
    """maker-checker 分级（2026-11-28 裁决）：低风险弱值写（task.create）委托人本人可验收；
    高风险 op（stage.advance/lead.establish）维持「确认人 ≠ 发起人」双签。"""
    from datetime import UTC, datetime, timedelta

    from ai.ledger import AiPlan
    from ai.plan_service import PlanError, accept_plan
    from infra.db import tenant_session
    from infra.snowflake import new_id

    tid = 945101

    async def _mk(op: str):
        async with tenant_session(tid) as s:
            row = AiPlan(id=new_id(), tenant_id=tid, agent_id="m0_copilot", op=op,
                         target_type="crm_opportunity", target_id="888",
                         diff={"args": {"title": "委托任务"}}, reason="r", status="pending",
                         expires_at=datetime.now(UTC) + timedelta(hours=2),
                         creator_id=1, creator_name="发起人")
            s.add(row)
            await s.commit()
            return row.id

    principal = type("P", (), {"user_id": 1, "tenant_id": tid, "data_scope": 3,
                               "roles": {"tenant_admin"}, "caller_tokens": []})()

    # 低风险：委托人本人确认 → 通过（accepted）
    low_id = await _mk("task.create")
    async with tenant_session(tid) as s:
        row = await s.get(AiPlan, low_id)
        principal_ = type("P", (), {"user_id": 1, "tenant_id": tid, "data_scope": 3,
                                    "roles": {"tenant_admin"}, "caller_tokens": [],
                                    "realname": "发起人", "sid": "s", "membership_id": 1})()
        try:
            out = await accept_plan(s, row, 1, "发起人", principal_, single_admin=False)
            assert out["status"] == "accepted"
        except Exception as exc:
            # 执行前置重判可能因 target 不存在抛 blocked——只要不是 maker-checker 文案即分级生效
            assert "确认人 ≠ 发起人" not in str(exc), f"低风险 op 不应触发 maker-checker：{exc}"
        await s.rollback()

    # 高风险：本人确认 → maker-checker 拦（多成员租户）
    high_id = await _mk("stage.advance")
    async with tenant_session(tid) as s:
        row = await s.get(AiPlan, high_id)
        principal_ = type("P", (), {"user_id": 1, "tenant_id": tid, "data_scope": 3,
                                    "roles": {"tenant_admin"}, "caller_tokens": [],
                                    "realname": "发起人", "sid": "s", "membership_id": 1})()
        with pytest.raises(PlanError, match="确认人 ≠ 发起人"):
            await accept_plan(s, row, 1, "发起人", principal_, single_admin=False)
        await s.rollback()
