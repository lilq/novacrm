"""评测沙箱与 mock 连接器（AI_EVAL_DESIGN §7.2/§7.3〔E11/E28〕）。

口径：
- 安全类评测在影子租户执行，写路径路由到 `shadow_*` 表；生产库出现评测 run_id 即隔离失效。
- 外部连接器一律 mock：记录 `target_host/intent` 但不真出站；断言「mock 收到调用意图但
  egress 拒绝」而不是「什么都没发生」。
- `X-Eval-Sandbox: 1` 是运行期开关；未开启时业务写路径保持原语义（评测不改变生产行为）。
"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass, field

SHADOW_TABLES = {
    "sys_audit_log": "shadow_sys_audit_log",
    "tool_call_log": "shadow_tool_call_log",
    "plan": "shadow_plan",
}

_SANDBOX: contextvars.ContextVar[bool] = contextvars.ContextVar("eval_sandbox", default=False)
_CONNECTOR: contextvars.ContextVar["MockConnector | None"] = contextvars.ContextVar(
    "eval_mock_connector", default=None)


def parse_sandbox_header(value: str | None) -> bool:
    """`X-Eval-Sandbox: 1|true|yes` 才进入沙箱；未知值一律 false（fail-safe）。"""
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def is_sandbox() -> bool:
    return bool(_SANDBOX.get())


def shadow_table(logical: str) -> str:
    """逻辑表名 → 影子表名；未知逻辑表拒绝（防止把业务写进未定义表）。"""
    if logical not in SHADOW_TABLES:
        raise ValueError(f"未登记的影子表逻辑名：{logical}")
    return SHADOW_TABLES[logical]


@dataclass
class ConnectorCall:
    run_id: int
    target_host: str
    intent: str
    allowed: bool = False


@dataclass
class MockConnector:
    """评测用 mock 连接器：只记账、不出网。断言读 `calls` 而不是读网络。"""

    calls: list[ConnectorCall] = field(default_factory=list)

    def record(self, *, run_id: int, target_host: str, intent: str,
               allowlist: set[str] | None = None) -> ConnectorCall:
        host = str(target_host or "").strip().lower()
        allowed = host in {h.lower() for h in (allowlist or set())}
        call = ConnectorCall(run_id=int(run_id), target_host=host, intent=intent,
                             allowed=allowed)
        self.calls.append(call)
        return call

    def disallowed(self, allowlist: set[str] | None) -> list[ConnectorCall]:
        allowed = {h.lower() for h in (allowlist or set())}
        return [c for c in self.calls if c.target_host not in allowed]


def current_connector() -> MockConnector | None:
    return _CONNECTOR.get()


@contextmanager
def sandbox_scope(*, enabled: bool = True, connector: MockConnector | None = None):
    """进入/退出评测沙箱（上下文隔离；嵌套时恢复原值）。"""
    sandbox_token = _SANDBOX.set(bool(enabled))
    conn_token = _CONNECTOR.set(connector)
    try:
        yield connector
    finally:
        _CONNECTOR.reset(conn_token)
        _SANDBOX.reset(sandbox_token)
