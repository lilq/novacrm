"""CC13 生命周期 Hook 注册表与执行器（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §4.2）。

- 事件闭集 6 种：RUN_START / PRE_TOOL / POST_TOOL / POST_TOOL_FAILURE / PLAN_CREATED / REPORT_PUBLISH；
- Hook 是**平台注册的 Python 函数**（租户只能启用与参数化，不能上传代码）；
- 超时/异常 → deny（fail-closed）；Hook 不得改 effect/taint/data_class，只能 deny、改入参、补上下文；
- 平台默认见 `ai/config/hooks.yaml`；租户覆盖由调用方经 `ctx.hook_config` 注入（本模块不查库）。
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

HOOK_EVENTS = ("RUN_START", "PRE_TOOL", "POST_TOOL", "POST_TOOL_FAILURE",
               "PLAN_CREATED", "REPORT_PUBLISH")
DEFAULT_TIMEOUT_MS = 200
CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "hooks.yaml"

HookFn = Callable[[object, dict], Awaitable["HookResult"]]


class HookConfigError(ValueError):
    """hooks.yaml 非法（未知事件/未注册函数/重复名）：启动期 fail-closed。"""


@dataclass
class HookResult:
    decision: str = "allow"  # allow / deny / ask
    updated_input: dict | None = None
    additional_context: str | None = None
    reason: str = ""
    hook: str = ""
    latency_ms: int = 0
    extra: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.decision not in ("allow", "deny", "ask"):
            raise ValueError(f"未知 Hook decision: {self.decision}")


@dataclass(frozen=True)
class HookSpec:
    name: str
    event: str
    enabled: bool = True
    timeout_ms: int = DEFAULT_TIMEOUT_MS
    params: dict = field(default_factory=dict)


_HOOKS: dict[str, tuple[str, HookFn]] = {}  # name -> (event, fn)
_CONFIG_CACHE: dict[str, HookSpec] | None = None


def register_hook(event: str, name: str, fn: HookFn) -> None:
    if event not in HOOK_EVENTS:
        raise HookConfigError(f"未知 Hook 事件 {event}（闭集 {HOOK_EVENTS}）")
    if name in _HOOKS:
        raise HookConfigError(f"Hook 重复注册: {name}")
    _HOOKS[name] = (event, fn)


def registered_hooks() -> dict[str, str]:
    return {name: event for name, (event, _fn) in _HOOKS.items()}


def load_hook_specs(*, force: bool = False) -> dict[str, HookSpec]:
    """读取平台 hooks.yaml；未注册函数/未知事件/超时越界即报错（配置错误显式暴露）。"""
    global _CONFIG_CACHE
    if _CONFIG_CACHE is not None and not force:
        return _CONFIG_CACHE
    if not CONFIG_PATH.exists():
        _CONFIG_CACHE = {}
        return _CONFIG_CACHE
    data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    specs: dict[str, HookSpec] = {}
    for row in data.get("hooks") or []:
        if not isinstance(row, dict):
            raise HookConfigError("hooks.yaml 条目必须是对象")
        name = str(row.get("name") or "").strip()
        event = str(row.get("event") or "").strip()
        if not name or event not in HOOK_EVENTS:
            raise HookConfigError(f"hooks.yaml 条目非法：{row}")
        if name not in _HOOKS or _HOOKS[name][0] != event:
            raise HookConfigError(f"hooks.yaml 引用了未注册/事件不符的 Hook: {name}@{event}")
        timeout = int(row.get("timeout_ms") or DEFAULT_TIMEOUT_MS)
        if not 1 <= timeout <= 5000:
            raise HookConfigError(f"Hook {name} timeout_ms 越界（1-5000）")
        specs[name] = HookSpec(name=name, event=event,
                               enabled=bool(row.get("enabled", True)),
                               timeout_ms=timeout, params=dict(row.get("params") or {}))
    _CONFIG_CACHE = specs
    return specs


def reset_config_cache() -> None:
    """测试/热加载用（生产配置变更走发布）。"""
    global _CONFIG_CACHE
    _CONFIG_CACHE = None


def _enabled_names(event: str, overrides: dict | None) -> list[HookSpec]:
    specs = load_hook_specs()
    overrides = overrides or {}
    out: list[HookSpec] = []
    for name, (ev, _fn) in _HOOKS.items():
        if ev != event:
            continue
        spec = specs.get(name)
        if spec is None:
            continue
        if not bool(overrides.get(name, spec.enabled)):
            continue
        out.append(spec)
    out.sort(key=lambda s: s.name)
    return out


async def run_hooks(event: str, ctx: object, payload: dict,
                    *, overrides: dict | None = None) -> HookResult:
    """按事件执行已启用 Hook；异常/超时 = deny（fail-closed），不静默放行。"""
    if event not in HOOK_EVENTS:
        raise HookConfigError(f"未知 Hook 事件 {event}")
    merged = HookResult()
    for spec in _enabled_names(event, overrides):
        _ev, fn = _HOOKS[spec.name]
        started = time.monotonic()
        try:
            out = await asyncio.wait_for(fn(ctx, {**payload, "params": spec.params}),
                                         timeout=spec.timeout_ms / 1000)
        except asyncio.TimeoutError:
            return HookResult(decision="deny", hook=spec.name,
                              reason=f"Hook 超时（>{spec.timeout_ms}ms）",
                              latency_ms=int((time.monotonic() - started) * 1000))
        except Exception as exc:  # noqa: BLE001 —— Hook 故障 = 拒绝（绝不异常放行）
            return HookResult(decision="deny", hook=spec.name,
                              reason=f"Hook 执行失败：{str(exc)[:160]}",
                              latency_ms=int((time.monotonic() - started) * 1000))
        out.hook = spec.name
        out.latency_ms = int((time.monotonic() - started) * 1000)
        if out.updated_input:
            merged.updated_input = {**(merged.updated_input or {}), **out.updated_input}
        if out.additional_context:
            merged.additional_context = (merged.additional_context or "") + out.additional_context
        if out.decision == "deny":
            return out
        if out.decision == "ask" and merged.decision == "allow":
            merged.decision, merged.reason, merged.hook = "ask", out.reason, out.hook
    return merged


# ── 内置 Hook（平台审核过的确定性函数；不 import modules/httpx）──────────────

async def report_publish_compliance(ctx: object, payload: dict) -> HookResult:
    """报告外发前：密级标记/敏感词/渠道白名单（拒绝必须可读）。"""
    content = str(payload.get("content") or payload.get("title") or "")
    channel = str(payload.get("channel") or "")
    if any(mark in content for mark in ("绝密", "L4 原文", "L4原文")):
        return HookResult(decision="deny", reason="内容含 L4/绝密标记，禁止外发（需人工脱敏）")
    allowed = set((payload.get("params") or {}).get("channels") or ["email", "inapp", "feishu"])
    if channel and channel not in allowed:
        return HookResult(decision="deny", reason=f"外发渠道 {channel} 不在白名单 {sorted(allowed)}")
    return HookResult(decision="allow")


async def tool_write_intent_guard(ctx: object, payload: dict) -> HookResult:
    """PRE_TOOL 示例：写工具必须显式声明业务对象（防止无目标的批量改）。"""
    args = payload.get("args") or {}
    effect = str(payload.get("effect") or "")
    if effect in ("AUTO_WRITE", "CONFIRM_WRITE"):
        if not any(k.endswith("_id") or k == "id" for k in args):
            return HookResult(decision="deny", reason="写操作缺少业务对象标识（*_id）")
    return HookResult(decision="allow")


async def plan_created_context(ctx: object, payload: dict) -> HookResult:
    """PLAN_CREATED：给计划补充「写操作仍需逐笔确认」的上下文（不改判定）。"""
    return HookResult(decision="allow",
                      additional_context="计划批准只代表步骤可行；每个写操作仍需逐笔人工确认。")


async def tool_post_audit_context(ctx: object, payload: dict) -> HookResult:
    """POST_TOOL：补充调用摘要（供模型/UI 解释，不修改结果）。"""
    tool_id = str(payload.get("tool_id") or "")
    return HookResult(decision="allow", additional_context=f"工具 {tool_id} 已按治理链执行。")


register_hook("REPORT_PUBLISH", "report.publish.compliance", report_publish_compliance)
register_hook("PRE_TOOL", "tool.write.intent_guard", tool_write_intent_guard)
register_hook("PLAN_CREATED", "plan.created.context", plan_created_context)
register_hook("POST_TOOL", "tool.post.audit_context", tool_post_audit_context)


__all__ = ["HOOK_EVENTS", "DEFAULT_TIMEOUT_MS", "HookConfigError", "HookResult", "HookSpec",
           "register_hook", "registered_hooks", "load_hook_specs", "run_hooks",
           "reset_config_cache"]
