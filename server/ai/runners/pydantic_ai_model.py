"""PydanticAI ↔ 自研 LLM Gateway 适配器（W2.1）。

目标：用 pydantic-ai 的编排能力，但**模型出口仍经 `infra.llm_gateway.chat_completion`**
（路由/密级/kill switch/熔断/记账全在网关内，不绕过治理）。

实现为 `pydantic_ai.models.Model` 子类：把 pydantic-ai 的 `ModelRequest/ModelResponse` 消息
转换为 OpenAI 风格 messages/tools，调用网关，再把结果转回 `ModelResponse`（TextPart/ToolCallPart）。
仅覆盖单步（system/user + 可选 tools）；多步工具循环由 `ai/runners/multi_step.py` 负责。
"""

from __future__ import annotations

import json
from typing import Any

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestParameters

from .call_context import GatewayCallContext


def _as_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return str(content)


class GatewayModel(Model):
    """把 pydantic-ai 的模型调用转接到自研 `infra/llm_gateway`。

    阶段 3.1：构造入参从 5 个散参数改为 `GatewayCallContext`，`request()` 整体透传——
    此前 `response_json` 写死 False、`temperature/max_tokens/call_data_class/state_truncated/
    require_serving/skill_version` 全丢，属于治理回归（密级闸按 L2 误解析、截断监控失效）。

    **每个 run 构造一个新实例**，不要缓存复用：`_last_result` 是单次调用的观测快照，
    复用会串号（run_id / trace_id / 耗时全是上一次的）。
    """

    def __init__(self, ctx: GatewayCallContext | None = None, *,
                 tenant_id: int | None = None, route_key: str | None = None,
                 agent_id: str | None = None, trace_id: str | None = None,
                 model_name: str = "novacrm-gateway") -> None:
        # 两种构造方式并存：新代码用 ctx；旧单测/调用点的散参数继续可用，但会被包成 ctx
        if ctx is None:
            if tenant_id is None or route_key is None:
                raise TypeError("GatewayModel 需要 ctx，或至少 tenant_id + route_key")
            ctx = GatewayCallContext(
                tenant_id=tenant_id, route_key=route_key,
                agent_id=agent_id or "a3_project", trace_id=trace_id,
            )
        self._ctx = ctx
        self._model_name = model_name
        # 最近一次网关调用的原始结果（runner 用它回填 model/endpoint/tokens/降级/耗时）
        self.last_result: Any | None = None

    @property
    def system(self) -> str:  # pydantic-ai 抽象属性：提供方系统标识
        return "novacrm-gateway"

    @property
    def model_name(self) -> str:
        return self._model_name

    def _to_openai(self, messages: list[ModelMessage]) -> list[dict]:
        out: list[dict] = []
        for m in messages:
            if isinstance(m, ModelRequest):
                sys_txt: list[str] = []
                user_txt: list[str] = []
                for p in m.parts:
                    if isinstance(p, SystemPromptPart):
                        sys_txt.append(p.content)
                    elif isinstance(p, UserPromptPart):
                        user_txt.append(_as_text(p.content))
                    elif isinstance(p, ToolReturnPart):
                        out.append({"role": "tool",
                                    "tool_call_id": str(getattr(p, "tool_call_id", "") or ""),
                                    "content": str(getattr(p, "content", ""))[:4000]})
                if sys_txt:
                    out.append({"role": "system", "content": "\n".join(sys_txt)})
                if user_txt:
                    out.append({"role": "user", "content": "\n".join(user_txt)})
            elif isinstance(m, ModelResponse):
                text: list[str] = []
                tcs: list[dict] = []
                for p in m.parts:
                    if isinstance(p, TextPart):
                        text.append(p.content)
                    elif isinstance(p, ToolCallPart):
                        args = p.args if isinstance(p.args, str) else json.dumps(p.args or {}, ensure_ascii=False)
                        tcs.append({"id": p.tool_call_id, "type": "function",
                                    "function": {"name": p.tool_name, "arguments": args}})
                msg: dict = {"role": "assistant", "content": "".join(text) or None}
                if tcs:
                    msg["tool_calls"] = tcs
                out.append(msg)
        return out

    def _to_openai_tools(self, mrp: ModelRequestParameters) -> list[dict]:
        tools: list[dict] = []
        for t in getattr(mrp, "function_tools", []) or []:
            schema = getattr(t, "parameters_json_schema", None) or {"type": "object", "properties": {}}
            tools.append({"type": "function", "function": {
                "name": getattr(t, "name", ""),
                "description": getattr(t, "description", "") or "",
                "parameters": schema,
            }})
        return tools

    async def request(self, messages: list[ModelMessage], model_settings: Any,
                      model_request_parameters: ModelRequestParameters) -> ModelResponse:
        import infra.llm_gateway as gw

        openai_msgs = self._to_openai(messages)
        tools = self._to_openai_tools(model_request_parameters)
        # model_settings 是 pydantic-ai 传进来的采样参数（temperature / max_tokens）——
        # 此前直接忽略，等于回调到 0.2/2048 默认值；现在合入上下文再统一透传。
        ctx = self._ctx.with_template(
            temperature=getattr(model_settings, "temperature", None),
            max_tokens=getattr(model_settings, "max_tokens", None),
        )
        res = await gw.chat_completion(
            messages=openai_msgs,
            tools=tools or None,
            tool_choice=("auto" if tools else None),
            **ctx.chat_kwargs(),
        )
        self.last_result = res
        parts: list = []
        content = getattr(res, "content", "") or ""
        if content:
            parts.append(TextPart(content))
        for tc in (getattr(res, "tool_calls", None) or []):
            fn = tc.get("function", {}) if isinstance(tc, dict) else {}
            parts.append(ToolCallPart(tool_name=str(fn.get("name") or ""),
                                      args=fn.get("arguments") or "{}",
                                      tool_call_id=str(tc.get("id") or "")))
        if not parts:
            parts.append(TextPart(""))
        return ModelResponse(parts=parts, model_name=self.model_name)


__all__ = ["GatewayModel"]
