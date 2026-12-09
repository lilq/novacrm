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


def _as_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return str(content)


class GatewayModel(Model):
    """把 pydantic-ai 的模型调用转接到自研 `infra/llm_gateway`。"""

    def __init__(self, *, tenant_id: int, route_key: str, agent_id: str,
                 trace_id: str | None = None, model_name: str = "novacrm-gateway") -> None:
        self._tenant_id = tenant_id
        self._route_key = route_key
        self._agent_id = agent_id
        self._trace_id = trace_id
        self._model_name = model_name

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
        res = await gw.chat_completion(
            tenant_id=self._tenant_id, route_key=self._route_key, messages=openai_msgs,
            tools=tools or None, tool_choice=("auto" if tools else None),
            response_json=False, agent_id=self._agent_id, run_id=None, trace_id=self._trace_id,
        )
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
