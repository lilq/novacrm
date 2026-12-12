"""ScriptedLlm——脚本化假 LLM（方案 M1 / ADR-056；对标 prodagent `src/runtime/llm.py`）。

按序弹出脚本项（`str` = 文本 / `{"tool_calls": [...]}` = 工具调用响应 / `LlmReply` =
字段覆盖），记录每次调用收到的 `messages` 与业务 kwargs 供断言；脚本耗尽返回哨兵
`"(script exhausted)"` 而非抛错（fail-visible：多轮数多于脚本数的用例可显式期待）。

与 `infra.llm_gateway.chat_completion` 签名兼容（kwargs 全收，`system/user_content`
与 `messages` 两种传法都展平记录），返回 `LlmResult` 形状的全字段对象——`MultiStepRunner`
（`llm_call=` 注入）与 `GatewayModel`（monkeypatch 网关）两条路径共用同一替身。
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

SENTINEL_TEXT = "(script exhausted)"


@dataclass(frozen=True)
class ScriptItem:
    """一项脚本：kind ∈ {text, tool_calls, reply}。"""

    kind: str
    payload: object = None


@dataclass(frozen=True)
class LlmReply:
    """原样覆盖返回字段（degraded/tokens/cost 等可注入）。"""

    content: str = ""
    tool_calls: list[dict] | None = None
    degraded: bool = False
    degraded_reason: str | None = None
    tokens_in: int = 6
    tokens_out: int = 3
    cost: float | None = 0.0
    model: str = "scripted-model"


@dataclass
class RecordedCall:
    """一次调用的事实：收到的 messages（深拷贝）与业务 kwargs。"""

    messages: list[dict]
    kwargs: dict


def _coerce(item) -> ScriptItem:
    if isinstance(item, ScriptItem):
        return item
    if isinstance(item, LlmReply):
        return ScriptItem("reply", item)
    if isinstance(item, str):
        return ScriptItem("text", item)
    if isinstance(item, dict) and "tool_calls" in item:
        return ScriptItem("tool_calls", item["tool_calls"])
    raise TypeError(f"无法识别的脚本项类型: {type(item).__name__}")


class ScriptedLlm:
    """确定性假 LLM：同脚本 → 同调用序列 → 同输出（M2 双种子下的确定性测试基座）。"""

    def __init__(
        self,
        script: list,
        *,
        model: str = "scripted-model",
        tokens_in: int = 6,
        tokens_out: int = 3,
        trace_id: str = "trace-scripted",
    ) -> None:
        self._script = [_coerce(item) for item in script]
        self._model = model
        self._tokens_in = tokens_in
        self._tokens_out = tokens_out
        self._trace_id = trace_id
        self.calls: list[RecordedCall] = []
        self.exhausted_calls = 0

    # -- 断言入口 -----------------------------------------------------------
    @property
    def messages_seen(self) -> list[list[dict]]:
        return [call.messages for call in self.calls]

    def recorded_kwargs(self, index: int) -> dict:
        return self.calls[index].kwargs

    # -- 网关兼容入口 -------------------------------------------------------
    async def __call__(self, **kw):
        messages = self._normalize_messages(kw)
        # 只记录与编排语义相关的 kwargs（过滤超长原文，保持断言可读）
        recorded = {k: copy.deepcopy(v) for k, v in kw.items()
                    if k in {"tenant_id", "route_key", "agent_id", "run_id",
                             "tools", "tool_choice", "response_json", "kind",
                             "state_truncated", "call_data_class"}}
        self.calls.append(RecordedCall(messages=messages, kwargs=recorded))

        if not self._script:
            self.exhausted_calls += 1
            return self._shape(LlmReply(content=SENTINEL_TEXT))
        item = self._script.pop(0)
        if item.kind == "text":
            return self._shape(LlmReply(content=str(item.payload)))
        if item.kind == "tool_calls":
            return self._shape(LlmReply(tool_calls=list(item.payload or [])))
        return self._shape(item.payload)  # reply：字段覆盖

    # -- 内部 ---------------------------------------------------------------
    @staticmethod
    def _normalize_messages(kw: dict) -> list[dict]:
        if kw.get("messages"):
            return copy.deepcopy(kw["messages"])
        messages: list[dict] = []
        if kw.get("system"):
            messages.append({"role": "system", "content": kw["system"]})
        if kw.get("user_content"):
            messages.append({"role": "user", "content": kw["user_content"]})
        return messages

    def _shape(self, reply: LlmReply) -> object:
        # LlmResult 形状的全字段对象（鸭子类型；不 import 网关以保持 tests 无依赖方向）
        return type("ScriptedResult", (), {
            "content": reply.content,
            "run_id": None,
            "endpoint_id": "scripted",
            "model": reply.model or self._model,
            "tokens_in": reply.tokens_in if reply.tokens_in else self._tokens_in,
            "tokens_out": reply.tokens_out if reply.tokens_out else self._tokens_out,
            "latency_ms": 1,
            "first_token_ms": None,
            "degraded": reply.degraded,
            "degraded_reason": reply.degraded_reason,
            "cost": reply.cost,
            "trace_id": self._trace_id,
            "tool_calls": reply.tool_calls,
            "evidence_tier": "smoke",
        })()


__all__ = ["ScriptedLlm", "ScriptItem", "LlmReply", "RecordedCall", "SENTINEL_TEXT"]
