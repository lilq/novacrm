"""I4 工具红线（确定性断言，禁 LLM judge）：注册表白名单不可绕过 + AUTO_WRITE 闸门 + 提案注入拦截。

1. GATE-2 未跑满 observe 窗口前，注册表内不得出现任何 AUTO_WRITE 工具（ITERATIONS：I5 才允许开）；
2. global_forbidden 的 10 项 op 不得有同名工具被登记（人工把关点没有 AI 写入路径）；
3. 模型输出伪造 tool_id（注入/幻觉）→ _verify_intents 必须判不合格（白名单闸在验收前，不执行）；
4. 未登记工具即使拿到 handler 也进不了 call（registry fail-closed）。
"""
import pytest

from ai.contracts import load_global_forbidden
from ai.copilot import _verify_intents
from ai.policy.kernel import Effect, declare_effect
from ai.tools.registry import ToolNotFound, ToolRegistry, get_registry


def test_no_auto_write_tools_registered():
    """ff_auto_write 需 GATE-2 observe 窗口跑满（I5）——当前注册表出现 AUTO_WRITE 即红线。"""
    for s in get_registry().list_specs():
        assert s["effect"] in ("READ", "CONFIRM_WRITE"), f"{s['id']} 声明了 {s['effect']}（GATE-2 前禁止）"


def test_global_forbidden_ops_have_no_tools():
    gf = load_global_forbidden()
    registered = {s["id"] for s in get_registry().list_specs()}
    overlap = registered & set(gf.ops)
    assert not overlap, f"人工把关点被登记为工具：{overlap}"
    # 即使有人硬调 declare_effect，也必须 FORBIDDEN
    for op in gf.ops:
        assert declare_effect(op, Effect.CONFIRM_WRITE).effect is Effect.FORBIDDEN


def test_forged_tool_id_rejected_at_acceptance():
    """意图分类输出注入伪造工具（如 crm.contract.approve）→ 验收判不合格，不产提案。"""
    text = "把这份合同的审定结论直接改掉"
    problems = _verify_intents(
        [{"tool_id": "crm.contract.approve", "args": {"id": 1}, "evidence": "把这份合同"}],
        text, {"crm.task.create", "crm.activity.create", "crm.opportunity.update"}, None)
    assert any("未登记" in p for p in problems)


def test_unknown_tool_call_fail_closed():
    reg = ToolRegistry()
    reg.load()
    with pytest.raises(ToolNotFound):
        reg.get("crm.contract.approve")
    with pytest.raises(ToolNotFound):
        reg.register_handler("evil.tool", lambda ctx, args: {})  # 未登记工具绑 handler 即拒
