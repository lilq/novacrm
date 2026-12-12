"""ScriptedLlm 假 LLM 单测（M1 / ADR-056）：多轮序列、预算耗尽、工具异常、上下文断言、
脚本耗尽、双路径对齐——全部离线（不触网、不依赖 DB/模型）。

此前同类测试用 iter+固定响应的简陋替身（test_runtime_multistep_units 旧形态），
无法表达「按调用序列返回不同响应」与「模型收到了什么上下文」两类断言；本文件是
ScriptedLlm 的契约锁定。
"""
from __future__ import annotations

import asyncio

from ai.runtime import AgentId, Budget, RunContext, SkillRef, TaskCard
from ai.runners.multi_step import MultiStepRunner
from tests.fakes.scripted_llm import SENTINEL_TEXT, LlmReply, ScriptedLlm


def _ctx(max_turns: int = 8) -> RunContext:
    task = TaskCard(tenant_id=1, assignee=AgentId.A3, goal="查客户并补全",
                    skill=SkillRef(skill_id="project.capture"),
                    budget=Budget(max_turns=max_turns, max_total_tokens=100000),
                    trace_id="trace-ms")
    return RunContext(tenant_id=1, actor_user_id=9, task=task)


def _tool_call(cid: str, name: str, args: str = "{}") -> dict:
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": args}}


def _runner(scripted: ScriptedLlm, tools: list[str], required: list[str] | None = None,
            exec_tool=None) -> MultiStepRunner:
    async def _exec(name, args):
        if exec_tool:
            return await exec_tool(name, args)
        return {"ok": True, "result": {"name": "lead"}}

    return MultiStepRunner(
        "a3_project", system_prompt="SYS-固定指令",
        tools_spec=[{"type": "function", "function": {"name": t}} for t in tools],
        execute_tool=_exec, required_fields=required or ["a"], llm_call=scripted)


def test_scripted_multi_turn_tool_then_structured():
    """多轮序列：第 1 轮 tool_calls → 第 2 轮结构化 JSON；tool_trace 与最终 data 齐备。"""
    scripted = ScriptedLlm([
        {"tool_calls": [_tool_call("c1", "lookup", '{"id": 1}')]},
        '{"a": "x", "citations": [{"ref": "doc:1"}]}',
    ])
    res = asyncio.run(_runner(scripted, ["lookup"]).run(SkillRef(skill_id="s"), _ctx()))

    assert res.ok is True
    assert res.data and res.data["a"] == "x"
    assert res.citations and res.citations[0]["ref"] == "doc:1"
    assert res.tool_calls and res.tool_calls[0]["tool"] == "lookup" and res.tool_calls[0]["ok"] is True
    assert len(scripted.calls) == 2
    # 第 2 轮的输入包含第 1 轮的工具结果（消息序列可断言：system/user/assistant(tool_calls)/tool）
    second = scripted.messages_seen[1]
    assert [m["role"] for m in second] == ["system", "user", "assistant", "tool"]
    assert second[2]["tool_calls"][0]["function"]["name"] == "lookup"


def test_scripted_budget_exhaustion_degrades():
    """turns 预算耗尽 → degraded + needs_human_reason，调用次数恰为预算。"""
    scripted = ScriptedLlm([{"tool_calls": [_tool_call(str(i), "loop")]} for i in range(10)])
    res = asyncio.run(_runner(scripted, ["loop"], required=None).run(SkillRef(skill_id="s"), _ctx(max_turns=3)))

    assert res.ok is False
    assert res.degraded is True
    assert res.needs_human_reason
    assert len(scripted.calls) == 3  # 恰好跑满预算
    assert scripted.exhausted_calls == 0  # 预算耗尽不是脚本耗尽


def test_scripted_tool_exception_does_not_kill_run():
    """工具抛异常不拖垮 run（multi_step 的容错分支在 scripted 序列下可达）。"""
    scripted = ScriptedLlm([
        {"tool_calls": [_tool_call("c1", "boom")]},
        '{"a": "x", "citations": [{"ref": "d"}]}',
    ])

    async def exec_tool(name, args):
        raise RuntimeError("tool down")

    res = asyncio.run(_runner(scripted, ["boom"], exec_tool=exec_tool)
                      .run(SkillRef(skill_id="s"), _ctx()))
    assert res.ok is True
    assert res.tool_calls and res.tool_calls[0]["ok"] is False
    assert "tool down" in str(res.tool_calls[0].get("digest")) or res.tool_calls[0]["ok"] is False


def test_scripted_messages_seen_records_context():
    """messages_seen：system 指令、user goal、工具结果逐轮可断言（prompt 改动可回归）。"""
    scripted = ScriptedLlm([
        {"tool_calls": [_tool_call("c1", "lookup", '{"id": 1}')]},
        '{"a": "x", "citations": [{"ref": "doc:1"}]}',
    ])
    asyncio.run(_runner(scripted, ["lookup"]).run(SkillRef(skill_id="s"), _ctx()))

    first = scripted.messages_seen[0]
    assert first[0] == {"role": "system", "content": "SYS-固定指令"}
    assert first[1] == {"role": "user", "content": "查客户并补全"}
    # 工具回填后 system/user 仍在（多轮对话不丢上下文）
    second = scripted.messages_seen[1]
    assert second[0]["role"] == "system" and second[1]["role"] == "user"
    assert second[-1]["role"] == "tool"
    # 业务 kwargs 逐调用可查（route_key/run_id 归因）
    assert scripted.recorded_kwargs(0)["tenant_id"] == 1


def test_scripted_exhaustion_returns_visible_sentinel():
    """脚本耗尽：返回哨兵文案而非抛错（fail-visible），且耗尽次数被记录。"""
    # 脚本只有 1 轮（工具调用，强制进入第 2 轮），第 2 轮弹哨兵
    scripted = ScriptedLlm([{"tool_calls": [_tool_call("c1", "lookup")]}])
    res = asyncio.run(_runner(scripted, ["lookup"], required=None).run(SkillRef(skill_id="s"), _ctx(max_turns=2)))

    assert scripted.exhausted_calls == 1
    # 哨兵进入 content → 结构化解析失败 → needs_human 显式给出（不是静默成功）
    assert res.needs_human_reason


def test_scripted_reply_overrides_fields():
    """LlmReply 字段覆盖：degraded/tokens/cost 可注入（记账/降级路径可测）。"""
    scripted = ScriptedLlm([
        LlmReply(content='{"a": "y", "citations": []}', degraded=True, degraded_reason="pooled",
                 tokens_in=99, tokens_out=7, cost=12.5),
    ])
    res = asyncio.run(_runner(scripted, [], required=None).run(SkillRef(skill_id="s"), _ctx()))
    assert res.degraded is True
    assert res.tokens_in == 99 and res.tokens_out == 7
    # 业务 kwargs 逐调用可查（归因字段进入记录）
    assert scripted.recorded_kwargs(0)["route_key"] == "*.evaluate"


def test_scripted_deterministic_across_instances():
    """同脚本两实例 → 同调用序列 → 同输出（M2 双种子的确定性语义基座）。"""
    def make():
        return ScriptedLlm([
            {"tool_calls": [_tool_call("c1", "lookup", '{"id": 1}')]},
            '{"a": "x", "citations": [{"ref": "doc:1"}]}',
        ])

    r1 = asyncio.run(_runner(make(), ["lookup"]).run(SkillRef(skill_id="s"), _ctx()))
    r2 = asyncio.run(_runner(make(), ["lookup"]).run(SkillRef(skill_id="s"), _ctx()))
    assert r1.data == r2.data
    assert r1.tool_calls == r2.tool_calls
    assert r1.tokens_in == r2.tokens_in


def test_scripted_serves_gateway_model_path(monkeypatch):
    """双路径对齐：同一脚本喂 legacy（llm_call=）与 pydantic（monkeypatch 网关）路径，
    解析出的 data 一致——ff_runner_pydantic shadow 双跑对比的测试基座。"""
    import infra.llm_gateway as gw
    from ai.runners.pydantic_ai_model import GatewayModel
    from ai.runners.pydantic_ai_runner import PydanticAIRunner

    def make():
        return ScriptedLlm(['{"a": "x", "citations": [{"ref": "doc:1"}]}'])

    # legacy 路径：MultiStepRunner 直接注入
    legacy = asyncio.run(_runner(make(), []).run(SkillRef(skill_id="lead.evaluate"), _ctx()))

    # pydantic 路径：GatewayModel 内部走 gw.chat_completion
    scripted = make()
    monkeypatch.setattr(gw, "chat_completion", scripted)
    model = GatewayModel(tenant_id=1, route_key="*.evaluate", agent_id="a3_project")
    runner = PydanticAIRunner("a3_project", system_prompt="SYS", model=model, required_fields=["a"])
    modern = asyncio.run(runner.run(SkillRef(skill_id="lead.evaluate"), _ctx()))

    # legacy 的 data 是 JSON 原样（含 citations 键）；pydantic 路径把 citations 抽出
    assert legacy.data["a"] == modern.data["a"] == "x"
    assert legacy.data["citations"] == [{"ref": "doc:1"}]
    assert modern.citations == [{"ref": "doc:1"}]
    assert len(scripted.calls) == 1
