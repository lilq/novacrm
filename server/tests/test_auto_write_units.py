"""A-08 单测：auto_write.yaml 白名单载体 / 试点租户闸 / ff_observe_shadow 消费者（P1-10 收口）。"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from ai.plan_service import (  # noqa: E402
    AUTO_APPLY_OPS,
    PILOT_TENANTS,
    is_pilot_tenant,
    observe_shadow_enabled,
)


def test_auto_write_ops_loaded_from_yaml_not_hardcoded():
    """白名单从 auto_write.yaml 加载（A-08：唯一载体）——4 个低风险 op 语义不变。"""
    assert AUTO_APPLY_OPS == frozenset({"record.create", "comment.create",
                                        "task.create", "task.recordOutcome"})


def test_pilot_tenants_empty_means_l1_disabled():
    """试点名单语义（验收「非试点租户 L1 = 0」）：名单内才是试点，名单外一律非试点。

    2026-11-27 首个 L1 开闸：名单含演示租户（auto_write.yaml，GATE-2 五条证据随行——
    gate_loop_engineering 停点断言已同步升级为「非空须证据」）；名单空 = 全局停用（原停点语义保留）。"""
    assert isinstance(PILOT_TENANTS, frozenset)
    assert is_pilot_tenant(12345) is False            # 名单外 = 非试点（核心验收不变）
    assert is_pilot_tenant(None) is False
    assert is_pilot_tenant(" ") is False
    if PILOT_TENANTS:                                  # 名单非空时：名单内必为试点（当前 = 演示租户）
        first = next(iter(PILOT_TENANTS))
        assert is_pilot_tenant(first) is True
        assert is_pilot_tenant(int(first)) is True     # int/str 双形态等价（雪花 id 过 2^53）


def test_task_debrief_declares_l1_for_auto_write_tool():
    """L1 试点治理对齐：task.debrief 的 tools_allow 含 crm.task.create，max_effect 必须是 AUTO_WRITE。

    否则修正后的 Effect 上限序会正确地把 AUTO_WRITE 工具压回人确认（技能声明与工具档漂移）。
    """
    from ai.copilot import _tool_skill_caps
    from ai.policy.kernel import Effect

    assert _tool_skill_caps().get("crm.task.create") is Effect.AUTO_WRITE


async def test_maybe_auto_apply_falls_back_to_plan_for_non_pilot(db_ready):
    """非试点租户：即使 ff_auto_write=True 且 op 在白名单内，也必须回落 Plan 提案（不自动执行）。"""
    from ai.plan_service import maybe_auto_apply
    from ai.tools.registry import ToolCallContext

    ctx = ToolCallContext(run_id=1, tenant_id=123456789, user_id=1,
                          permissions={}, caller_tokens=[], data_scope=1)
    result = await maybe_auto_apply(
        db_ready, tenant_id=123456789, run_id=1, agent_id="m0_copilot", on_behalf=None,
        op="task.create", args={}, proposed_by=1, proposed_name="x",
        ff_auto_write=True, overlay={}, ctx=ctx)
    assert result is None, "非试点租户不得自动执行"


async def test_maybe_auto_apply_executes_l1_under_aw_skill(db_ready):
    """L1 试点回归：task.debrief=AUTO_WRITE + a3=AUTO_WRITE + ff_auto_write → auto_applied。"""
    from ai.copilot import _tool_skill_caps
    from ai.plan_service import PILOT_TENANTS, maybe_auto_apply
    from ai.policy.kernel import Effect
    from ai.tools.registry import ToolCallContext, get_registry
    from infra.db import tenant_session

    if not PILOT_TENANTS:
        pytest.skip("无试点租户")
    tid = int(next(iter(PILOT_TENANTS)))
    reg = get_registry()
    reg.load()
    old = reg._tools["crm.task.create"].handler

    async def fake(ctx, args):
        return {"task_id": "l1-task", "version": 1}

    reg.register_handler("crm.task.create", fake)
    try:
        async with tenant_session(tid) as s:
            ctx = ToolCallContext(run_id=1, tenant_id=tid, user_id=1,
                                  permissions={"crm": ["write"]}, caller_tokens=[], data_scope=3)
            ctx.skill_max_effect = _tool_skill_caps().get("crm.task.create")
            assert ctx.skill_max_effect is Effect.AUTO_WRITE
            out = await maybe_auto_apply(
                s, tenant_id=tid, run_id=1, agent_id="m0_copilot", on_behalf=None,
                op="task.create", args={"title": "L1 试点"}, proposed_by=1, proposed_name="x",
                ff_auto_write=True, overlay={}, ctx=ctx, tool_id="crm.task.create")
            assert out and out["status"] == "auto_applied" and out["tool_id"] == "crm.task.create"
            await s.rollback()
    finally:
        reg._tools["crm.task.create"].handler = old


async def test_maybe_auto_apply_rejects_non_auto_write_tool(db_ready):
    """GATE-2 回归：op 在白名单不代表可以绕过人确认——工具声明档必须是 AUTO_WRITE。

    record.create 白名单里同时有 crm.activity.create（CONFIRM_WRITE）：此前只查 op，
    会在试点租户直接执行 CONFIRM_WRITE 工具（人确认闸被跳过）。"""
    from ai.plan_service import PILOT_TENANTS, maybe_auto_apply
    from ai.tools.registry import ToolCallContext

    if not PILOT_TENANTS:
        pytest.skip("无试点租户")
    tid = int(next(iter(PILOT_TENANTS)))
    ctx = ToolCallContext(run_id=1, tenant_id=tid, user_id=1,
                          permissions={"crm": ["write"]}, caller_tokens=[], data_scope=3)
    out = await maybe_auto_apply(
        db_ready, tenant_id=tid, run_id=1, agent_id="a3_project", on_behalf=None,
        op="record.create", args={"activity_type": 2, "activity_type_id": 1, "content": "x"},
        proposed_by=1, proposed_name="x", ff_auto_write=True, overlay={},
        ctx=ctx, tool_id="crm.activity.create")
    assert out is None, "CONFIRM_WRITE 工具不得走 auto_applied"
    # 工具与 op 的官方映射不一致（lead.create 共享 record.create）同样不得自动执行
    out2 = await maybe_auto_apply(
        db_ready, tenant_id=tid, run_id=1, agent_id="a3_project", on_behalf=None,
        op="record.create", args={"project_name": "x"}, proposed_by=1, proposed_name="x",
        ff_auto_write=True, overlay={}, ctx=ctx, tool_id="crm.lead.create")
    assert out2 is None, "共享 op 的工具不得借用 OP_TOOL 反查执行"


async def test_observe_shadow_default_on_and_explicit_off(db_ready):
    """ff_observe_shadow（P1-10）：默认开（无行 = 开）；租户级行 enabled=false 显式关。"""
    from sqlalchemy import text

    from infra.db import tenant_session
    from infra.snowflake import new_id
    from modules.identity.models import SysFeatureFlag

    tid = 991002
    # 默认开（无行）
    async with tenant_session(tid) as session:
        assert await observe_shadow_enabled(session, tid) is True
    # 显式关（租户级行 enabled=false；读写都经绑定租户会话——RLS WITH CHECK 要求）
    async with tenant_session(tid) as session:
        session.add(SysFeatureFlag(id=new_id(), tenant_id=tid, flag_key="ff_observe_shadow", enabled=False))
        await session.commit()
    try:
        async with tenant_session(tid) as session:
            assert await observe_shadow_enabled(session, tid) is False
    finally:
        async with tenant_session(tid) as session:
            await session.execute(text(
                "DELETE FROM sys_feature_flag WHERE tenant_id = :t AND flag_key = 'ff_observe_shadow'"),
                {"t": tid})
            await session.commit()
    # 关闭删除后恢复开
    async with tenant_session(tid) as session:
        assert await observe_shadow_enabled(session, tid) is True
