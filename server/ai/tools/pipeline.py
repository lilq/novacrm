"""HM3 守卫管线五阶段执行体（AI_HARNESS_MIGRATION_DESIGN §4.1）。

从 registry.py 抽出（文件大小棘轮 + 管线/咽喉分离）：判定权威仍在 registry.decide →
kernel.declare_effect，本模块只承载阶段步骤（行为与 v1 单函数版逐行等价）。
步骤顺序基线 = registry.PIPELINE_* 常量，由 check_contracts 机检（改序须显式更新基线）。

monkeypatch 面：Valkey 一律经 `ai.tools.registry.get_valkey()` 模块属性解析
（test_tool_units 以此替换 stub）——本模块不得直接 import infra.cache。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ai.tools.spec import (
    CONSECUTIVE_FAIL_LIMIT, IDEM_TTL_SECONDS, Effect, ToolBadArgs, ToolBlacklisted,
    ToolBusy, ToolError, ToolNotFound, ToolPermDenied, ToolTimeout, ToolUpstream,
    ToolSpec, WRITE_EFFECTS,
)

if TYPE_CHECKING:  # 类型引用（运行期经参数传入，避免 import 环）
    from ai.tools.registry import ToolCallContext, ToolRegistry


@dataclass
class _CallState:
    """一次 call 的可变执行上下文（不跨调用复用）。"""

    taint_at_call: int = 0          # PRE 阶段冻结的判定输入（handler 回写前的 taint）
    spec: "ToolSpec | None" = None
    decision: "object | None" = None  # kernel.Decision
    args: dict = field(default_factory=dict)  # 归一化后参数（幂等键/审计 digest 的输入）
    idem_key: str | None = None
    args_hash: str | None = None
    prior: dict | None = None       # 幂等重放命中时短路返回
    handler_succeeded: bool = False
    result: dict | None = None


def _valkey():
    """经 registry 模块属性解析（保留测试 monkeypatch 面）。"""
    from ai.tools import registry as _registry_mod

    return _registry_mod.get_valkey()


async def _run_hooks(ctx: "ToolCallContext", event: str, payload: dict):
    """CC13：Hook 总开关在 ctx（生产由 ff_lifecycle_hooks 解析）；异常不外抛。"""
    if not getattr(ctx, "hooks_enabled", False):
        return None
    try:
        from ai.hooks import run_hooks

        return await run_hooks(event, ctx, payload,
                               overrides=getattr(ctx, "hook_config", None))
    except Exception as exc:  # noqa: BLE001 —— Hook 是叠加面，失败按调用点策略处理
        from ai.tools.registry import log

        await log.awarning("hook run failed", event=event, error=str(exc))
        return None


async def _failure_hooks(ctx: "ToolCallContext", tool_id: str, exc: BaseException) -> None:
    await _run_hooks(ctx, "POST_TOOL_FAILURE",
                     {"tool_id": tool_id, "error": str(exc)[:200],
                      "error_code": getattr(exc, "code", type(exc).__name__)})


async def stage_pre(reg: "ToolRegistry", ctx: "ToolCallContext", tool_id: str, args: dict,
                    st: _CallState) -> None:
    """Stage 1 PRE（可重排、可插拔策略链）：入口拒绝面。"""
    st.taint_at_call = int(ctx.taint or 0)  # 在 handler 可能回写 taint 之前冻结判定输入
    try:
        st.spec = reg.get(tool_id)
    except ToolNotFound as exc:
        await reg._audit_call(ctx, tool_id, None, tool_id, "not_registered",
                              args=args, declared="UNKNOWN", decided="FORBIDDEN",
                              error_code=exc.code)
        raise
    spec = st.spec
    if tool_id in ctx.blacklisted:
        await reg._audit_call(ctx, tool_id, spec, tool_id, "blacklisted",
                              args=args, declared=spec.effect.value, decided="FORBIDDEN")
        raise ToolBlacklisted(
            f"工具 {tool_id} 本次运行连续失败已达 {CONSECUTIVE_FAIL_LIMIT} 次，已拉黑（P1）")
    # skill.tools_allow 非空 = 显式白名单（空列表沿用历史语义「未声明工具限制」，
    # 避免把 READ 技能/空声明技能误伤；白名单一旦声明，越界调用即拒）。
    if ctx.skill_tools_allow and tool_id not in ctx.skill_tools_allow:
        await reg._audit_call(ctx, tool_id, spec, tool_id, "denied",
                              args=args, declared=spec.effect.value, decided="FORBIDDEN")
        raise ToolPermDenied(
            f"{tool_id} 不在 skill tools_allow 内（SKILL.TOOL_NOT_ALLOWED；不重试）",
            reason_code="SKILL.TOOL_NOT_ALLOWED",
            hint="该工具不在当前技能白名单；请改用允许的工具，或结束并如实上报")
    # HM3：租户/场景 PRE checker（配置驱动；deny 即拒并留审计，异常显式包装不静默放行）
    for name in (spec.pre_checkers or []):
        from ai.tools import checkers as _checkers

        fn = _checkers.get_pre_checker(name)
        if fn is None:
            raise ToolUpstream(f"pre checker 未注册: {name}（ai/tools/checkers.py）")
        try:
            await fn(ctx, spec, st.args or args)
        except ToolError as exc:
            await reg._audit_call(ctx, tool_id, spec, tool_id, "denied",
                                  args=args, declared=spec.effect.value,
                                  decided="FORBIDDEN", error_code=f"{name}:{exc.code}")
            raise
        except Exception as exc:  # noqa: BLE001 —— checker 自身故障 = 显式失败而非放行
            raise ToolUpstream(f"pre checker {name} 执行失败：{exc}") from exc
    # CC13 PRE_TOOL：可 deny / 改入参；改后的参数仍需走 GUARD 归一与校验
    hr = await _run_hooks(ctx, "PRE_TOOL", {
        "tool_id": tool_id, "effect": spec.effect.value, "args": st.args or args})
    if hr is not None:
        if hr.decision == "deny":
            await reg._audit_call(ctx, tool_id, spec, tool_id, "denied",
                                  args=args, declared=spec.effect.value, decided="FORBIDDEN",
                                  error_code=f"HOOK:{hr.hook or 'unknown'}")
            raise ToolPermDenied(
                f"{tool_id} 被生命周期 Hook 拒绝：{hr.reason}",
                reason_code="HOOK.DENY", hint=hr.reason or "请调整入参或联系管理员")
        if hr.updated_input:
            st.args = {**(st.args or args), **hr.updated_input}


def _denial_hint(reason: str) -> str:
    """CC8：把判定原因翻译成模型可执行的一句话（不泄露策略内部细节）。"""
    if reason == "GLOBAL_FORBIDDEN":
        return "该操作属全局禁列，任何角色都不能执行；请改用其他方式或结束并上报"
    if reason == "SKILL_CAP":
        return "该操作超出当前技能允许的 Effect；请生成建议/Plan，而不是直接执行"
    if reason == "AGENT_CAP":
        return "该操作超出当前 Agent 能力上限；请转交有权限的 Agent 或人工处理"
    if reason == "OVERLAY_CAP":
        return "租户策略收窄了该操作；请按租户允许的范围操作或联系管理员"
    if reason == "DATA_CLASS":
        return "目标数据密级超出当前模型档；请改用允许的模型/脱敏数据，或人工处理"
    if reason == "TAINT_CAP":
        return "当前内容含外部污点，不能自动写；请生成 Plan 由人确认"
    if reason == "PERM_DENIED":
        return "当前成员缺少该操作权限；请走审批/授权流程或联系管理员"
    return "该操作被治理策略拒绝；请不要用相同参数重试，改用允许的方式或结束并上报"


async def stage_guard(reg: "ToolRegistry", ctx: "ToolCallContext", tool_id: str, args: dict,
                      st: _CallState, requested_effect: Effect | None) -> None:
    """Stage 2 GUARD（monotonic 底线，顺序不可重排）：四源判定 → 参数校验 → handler 绑定。"""
    spec = st.spec
    decision = reg.decide(ctx, spec, taint=st.taint_at_call, requested_effect=requested_effect)
    if not decision.allowed or decision.effect is Effect.FORBIDDEN:
        await reg._audit_call(ctx, tool_id, spec, tool_id, "denied",
                              args=args, declared=spec.effect.value,
                              decided=decision.effect.value, error_code=decision.reason)
        raise ToolPermDenied(
            f"{tool_id} 被拒：{decision.reason}（不重试；这是治理的正确行为）",
            reason_code=decision.reason,
            hint=_denial_hint(decision.reason))
    st.decision = decision
    try:
        st.args = reg._normalize_args(spec, st.args or args)
        reg._validate_args(spec, st.args)
    except ToolBadArgs as exc:
        await reg._audit_call(ctx, tool_id, spec, tool_id, "bad_args",
                              args=args, declared=spec.effect.value,
                              decided=decision.effect.value, error_code=exc.code)
        raise

    if spec.handler is None:
        await reg._audit_call(ctx, tool_id, spec, tool_id, "upstream_error",
                              args=args, declared=spec.effect.value,
                              decided=decision.effect.value, error_code="TOOL.NO_HANDLER")
        raise ToolUpstream(f"工具 {tool_id} 无 handler（组装层未注入实现）")


async def stage_approval(reg: "ToolRegistry", ctx: "ToolCallContext", tool_id: str,
                         st: _CallState, require_auto_write: bool) -> None:
    """Stage 3 APPROVAL（fail-closed 缝）：自动执行压档回落 + 幂等占坑（重放短路）。"""
    spec, args, decision = st.spec, st.args, st.decision
    if require_auto_write and decision.effect is not Effect.AUTO_WRITE:
        # taint/overlay/skill 把 AUTO_WRITE 压档 → 不自动执行，回落到 Plan 提案（人确认）
        await reg._audit_call(ctx, tool_id, spec, tool_id, "denied",
                              args=args, declared=spec.effect.value,
                              decided=decision.effect.value,
                              error_code=decision.reason or "AUTO_WRITE_REQUIRED")
        raise ToolPermDenied(
            f"{tool_id} 当前定级为 {decision.effect.value}（{decision.reason or '需人工确认'}），"
            "不得自动执行（不重试）")

    # 幂等（写档）：run_id+tool+args_hash，Valkey 快路径 + DB 持久账本（唯一键防并发双写）
    if spec.effect in WRITE_EFFECTS and spec.idempotency.get("key"):
        st.args_hash = hashlib.sha256(json.dumps(st.args, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:32]
        st.idem_key = f"ai:tool:idem:{ctx.run_id}:{tool_id}:{st.args_hash}"
        try:
            cached = await _valkey().get(st.idem_key)
            if cached:
                result = json.loads(cached)
                result["replayed"] = True
                await reg._audit_call(ctx, tool_id, spec, tool_id, "replayed",
                                      args=args, declared=spec.effect.value,
                                      decided=decision.effect.value, result=result,
                                      idem_key=st.idem_key)
                st.prior = result
                return
        except Exception as exc:  # 缓存不可用 → DB 账本兜底；不因缓存故障误拒写  # noqa: BLE001
            from ai.tools.registry import log

            await log.awarning("idempotency cache check failed", tool=tool_id, error=str(exc))
        try:
            prior = await reg._idem_reserve(ctx, st.idem_key, tool_id, st.args_hash)
        except ToolBusy:
            await reg._audit_call(ctx, tool_id, spec, tool_id, "denied",
                                  args=args, declared=spec.effect.value,
                                  decided=decision.effect.value, error_code=ToolBusy.code,
                                  idem_key=st.idem_key)
            raise
        except Exception as exc:  # DB 不可用：降级为 Valkey 语义（告警，不阻断执行）  # noqa: BLE001
            from ai.tools.registry import log

            await log.awarning("idempotency db unavailable", tool=tool_id, error=str(exc))
            prior = None
        if prior is not None:
            prior["replayed"] = True
            try:
                await _valkey().set(st.idem_key, json.dumps(prior, ensure_ascii=False, default=str),
                                    ex=IDEM_TTL_SECONDS)
            except Exception as exc:  # noqa: BLE001 —— 幂等缓存回写为尽力而为
                from ai.tools.registry import log

                await log.awarning("idem cache set (replay) failed", tool=tool_id, error=str(exc))
            await reg._audit_call(ctx, tool_id, spec, tool_id, "replayed",
                                  args=args, declared=spec.effect.value,
                                  decided=decision.effect.value, result=prior,
                                  idem_key=st.idem_key)
            st.prior = prior


async def stage_execute(reg: "ToolRegistry", ctx: "ToolCallContext", tool_id: str,
                        st: _CallState) -> None:
    """Stage 4 EXECUTE（around）：并发锁 + 超时 + 异常分派（计失败 vs 不计失败）。"""
    spec, args, decision = st.spec, st.args, st.decision
    async with reg._concurrency_lock(ctx, spec, args):
        try:
            result = await asyncio.wait_for(spec.handler(ctx, args), timeout=spec.timeout_ms / 1000)
        except asyncio.TimeoutError as exc:
            reg._count_failure(ctx, tool_id)
            await _failure_hooks(ctx, tool_id, ToolTimeout(f"工具 {tool_id} 超时"))
            await reg._audit_call(ctx, tool_id, spec, tool_id, "timeout",
                                  args=args, declared=spec.effect.value,
                                  decided=decision.effect.value, error_code=ToolTimeout.code,
                                  idem_key=st.idem_key)
            raise ToolTimeout(f"工具 {tool_id} 超时（>{spec.timeout_ms}ms，TOOLS §4）") from exc
        except ToolPermDenied as exc:
            await reg._audit_call(ctx, tool_id, spec, tool_id, "denied",
                                  args=args, declared=spec.effect.value,
                                  decided=decision.effect.value, error_code=exc.code,
                                  idem_key=st.idem_key)
            raise  # 权限拒绝不计失败、不拉黑、不重试（§4.3：正确行为）
        except (ToolBadArgs, ToolNotFound) as exc:
            await reg._audit_call(ctx, tool_id, spec, tool_id, "bad_args",
                                  args=args, declared=spec.effect.value,
                                  decided=decision.effect.value, error_code=exc.code,
                                  idem_key=st.idem_key)
            raise  # 调用方构造错误，不计入工具故障
        except ToolError as exc:
            reg._count_failure(ctx, tool_id)
            await _failure_hooks(ctx, tool_id, exc)
            await reg._audit_call(ctx, tool_id, spec, tool_id, "upstream_error",
                                  args=args, declared=spec.effect.value,
                                  decided=decision.effect.value, error_code=exc.code,
                                  idem_key=st.idem_key)
            raise
        except Exception as exc:
            reg._count_failure(ctx, tool_id)
            await _failure_hooks(ctx, tool_id, exc)
            await reg._audit_call(ctx, tool_id, spec, tool_id, "upstream_error",
                                  args=args, declared=spec.effect.value,
                                  decided=decision.effect.value, error_code=ToolUpstream.code,
                                  idem_key=st.idem_key)
            raise ToolUpstream(f"工具 {tool_id} 执行失败：{exc}") from exc

        if not isinstance(result, dict):
            result = {"result": result}
        st.handler_succeeded = True
        st.result = result


async def stage_post(reg: "ToolRegistry", ctx: "ToolCallContext", tool_id: str,
                     st: _CallState) -> None:
    """Stage 5 POST（顺序固定）：污点回写 → 字段治理 → 落盘 → 幂等完成 → 审计。

    幂等存的是治理/落盘后的 result（重放方拿到摘要而非全量——乱序会让
    hidden/masked 字段经幂等账本泄漏原值）。
    """
    from ai.tools.registry import log

    spec, args, decision = st.spec, st.args, st.decision
    result = st.result
    # 污点回写（TOOLS §6.3 R3）：外部内容/混合来源的 taint 随 run 传播，后续调用由 kernel 压档
    try:
        ctx.taint = max(int(ctx.taint or 0), int(result.get("taint") or 0))
    except (TypeError, ValueError):
        log.debug("taint cast skipped", tool=tool_id)
    # READ 字段治理（D4）：hidden/masked/aggregate_only 在结果出口统一执行
    result = reg._apply_field_policies(spec, result)
    result = reg._spill_large_result(ctx, spec, result)
    # CC13 POST 链：post_checkers（此前声明未执行）+ POST_TOOL Hook（只标记/补上下文，不回滚写）
    for name in (spec.post_checkers or []):
        from ai.tools import checkers as _checkers

        fn = _checkers.get_post_checker(name)
        if fn is None:
            result = {**result, "post_checker_error": f"未注册: {name}"}
            continue
        try:
            await fn(ctx, spec, args)
        except Exception as exc:  # noqa: BLE001 —— 后置检查失败显式标记，不静默放行
            await _failure_hooks(ctx, tool_id, exc)
            result = {**result, "post_checker_error": f"{name}: {str(exc)[:120]}"}
    hr = await _run_hooks(ctx, "POST_TOOL", {
        "tool_id": tool_id, "effect": spec.effect.value, "result": result})
    if hr is not None:
        if hr.additional_context:
            result = {**result, "hook_context": hr.additional_context[:500]}
        if hr.decision == "deny":
            result = {**result, "hook_denied": True, "hook_reason": hr.reason[:200]}
    if st.idem_key:
        try:
            await reg._idem_complete(ctx, st.idem_key, result)
        except Exception as exc:  # noqa: BLE001
            await log.awarning("idempotency db complete failed", tool=tool_id, error=str(exc))
        try:
            await _valkey().set(st.idem_key, json.dumps(result, ensure_ascii=False, default=str),
                                ex=IDEM_TTL_SECONDS)
        except Exception as exc:  # noqa: BLE001 —— 幂等缓存回写为尽力而为
            await log.awarning("idem cache set failed", tool=tool_id, error=str(exc))
    await reg._audit_call(ctx, tool_id, spec, tool_id, "executed",
                          args=args, declared=spec.effect.value,
                          decided=decision.effect.value, result=result,
                          idem_key=st.idem_key)
    log.info("tool call", tool=tool_id, run=ctx.run_id, tenant=ctx.tenant_id,
             effect_declared=spec.effect.value, effect_decided=decision.effect.value,
             taint=ctx.taint)
    st.result = result


__all__ = ["_CallState", "stage_pre", "stage_guard", "stage_approval", "stage_execute",
           "stage_post"]
