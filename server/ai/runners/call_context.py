"""网关调用上下文（阶段 3.1）：把「一次模型调用的治理参数」收成一个对象。

为什么需要它：`chat_completion` 有 20 个参数，其中 6 个是治理属性（密级、状态截断、服务约束、
技能版本、run 归因、超时池），此前由 33 处调用点各写一遍；`GatewayModel` 只透传 4 个，
其余全丢——实测后果是 `call_data_class` 丢失让 L3/L4 按 L2 解析路由（密级闸失效）、
`state_truncated` 丢失让 `truncated_state_count ≤10%` 监控失效。

现在统一为 `GatewayCallContext`：dispatch 构造一次，runner 整体透传；契约单测断言
「两条路径落到网关的 kwargs 完全相同」，比事后比记账数字更早暴露偏差。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GatewayCallContext:
    """一次模型调用的全部治理参数（不含 prompt 正文——正文由 skill 渲染，动态生成）。"""

    tenant_id: int
    route_key: str
    agent_id: str
    skill_version: str = "v1"
    run_id: int | None = None
    trace_id: str | None = None
    call_data_class: int | None = None
    state_truncated: bool | None = None
    require_serving: str | None = None
    pool_wait_s: float = 0.0
    response_json: bool = False
    temperature: float = 0.2
    max_tokens: int = 2048
    # kind 决定 cost_pool：business → tenant 池，其余（shadow/eval/judge/ingest）→ platform 池
    kind: str | None = None
    # 影子对比：指向被复制的 legacy run（仅 kind='shadow' 时使用）
    shadow_of_run_id: int | None = None
    extra: dict = field(default_factory=dict)

    def chat_kwargs(self) -> dict:
        """转成 `chat_completion` 的 kwargs（**唯一**出口，禁止调用点自拼）。

        只列网关真实存在的参数名；多传会 TypeError，所以这里是白名单而非 `vars(self)`。
        """
        kw = {
            "tenant_id": self.tenant_id,
            "route_key": self.route_key,
            "agent_id": self.agent_id,
            "skill_version": self.skill_version,
            "trace_id": self.trace_id,
            "call_data_class": self.call_data_class,
            "state_truncated": self.state_truncated,
            "require_serving": self.require_serving,
            "pool_wait_s": self.pool_wait_s,
            "response_json": self.response_json,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if self.run_id is not None:
            kw["run_id"] = self.run_id
        if self.kind is not None:
            kw["kind"] = self.kind
        return kw

    def with_template(self, *, temperature: float | None = None, max_tokens: int | None = None) -> "GatewayCallContext":
        """派生一份改过采样参数的副本（pydantic-ai 的 `model_settings` 会走这里）。"""
        from dataclasses import replace

        return replace(
            self,
            temperature=self.temperature if temperature is None else temperature,
            max_tokens=self.max_tokens if max_tokens is None else max_tokens,
        )


__all__ = ["GatewayCallContext"]
