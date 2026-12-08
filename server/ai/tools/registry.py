"""Tool Registry + 执行器（I4；ToolSpec v2 全字段生效 + 运行期契约，ITERATIONS §7 / TOOLS §4/§8.3 / CONTRACTS §3.5）。

契约逐项（全部可被用例覆盖——I4 验收句）：
  - 注册校验：未登记工具 → TOOL.NOT_REGISTERED（未知即拒，fail-closed）
  - Effect 定级：kernel.declare_effect（global_forbidden 取最小；ToolSpec.max_effect_cap 为硬上限）；
    FORBIDDEN → ToolPermDenied **不重试**，产出「受限说明」（正确行为不是故障，AI_DESIGN §4.3）
  - 功能权限：rbac.has(principal.permissions ∩ required_permission)（判定链步骤 2 的权限源，I4 拆分独立）
  - 租户 overlay：tighten.tools.deny（只增不减）+ max_effect（只降不升）在**执行期**同样生效（D25）
  - 污点：结果 taint 回写 ctx，后续工具调用按 taint≥3 压 AUTO_WRITE（TOOLS §6.3 R3）
  - 超时：工具默认 30s（asyncio.wait_for）→ TOOL.TIMEOUT 可解释错误
  - 连续失败：同工具连续 5 次失败 → 本次 run 拉黑（TOOL.BLACKLISTED）+ P1 告警日志
  - 幂等：键 run_id+tool+args_hash（Gateway 生成语义），valkey 持久 24h；重放不产生第二条写
  - 大结果：超 ToolSpec.max_result_bytes（且不突破 50k 字符上下文硬顶）落盘，只回摘要 + file_ref
  - args 校验：required/类型/未知参数均 fail-closed，并做无害归一（数字串→整数、ID 整数→字符串）
  - 审计：每次 call（含拒绝/参数错/超时/上游失败/重放）写 tool_call_log（失败不阻断原语义）

依赖方向：本模块只 import ai./infra.；业务 handler 由 api 组装层注入（ai/ 禁 import modules，G0-2）。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Callable
from uuid import uuid4

from ai.contracts import EFFECT_ORDER, load_tool_registry
from ai.policy.kernel import Decision, Effect, declare_effect
from ai.policy.rbac import has as rbac_has
from infra.cache import get_valkey
from infra.config import get_settings
from infra.log import get_logger

log = get_logger("ai.tools")

MAX_RESULT_CHARS = 50_000          # 工具结果 >50k 字符落盘（AI_DESIGN §9-5；上下文硬顶）
MAX_RESULT_SUMMARY_CHARS = 600
CONSECUTIVE_FAIL_LIMIT = 5          # 同工具连续 5 次失败 → 本次 run 拉黑（TOOLS §8.3）
IDEM_TTL_SECONDS = 24 * 3600        # 幂等持久 24h（GATE-1 G1-6 口径）
WRITE_EFFECTS = {Effect.AUTO_WRITE, Effect.CONFIRM_WRITE}
_HIDDEN = object()                  # field_policies=hidden 的删除哨兵


class ToolError(Exception):
    code = "TOOL.ERROR"

    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.message = msg


class ToolNotFound(ToolError):
    code = "TOOL.NOT_REGISTERED"


class ToolPermDenied(ToolError):
    code = "TOOL.PERM_DENIED"  # 不重试（TOOLS §8.3）；产受限说明


class ToolBlacklisted(ToolError):
    code = "TOOL.BLACKLISTED"


class ToolTimeout(ToolError):
    code = "TOOL.TIMEOUT"


class ToolBadArgs(ToolError):
    code = "TOOL.BAD_ARGS"


class ToolUpstream(ToolError):
    code = "TOOL.UPSTREAM_ERROR"


class ToolBusy(ToolError):
    """并发/幂等执行中（可重试，非故障）；crm_routes 映射 409。"""
    code = "TOOL.BUSY"


@dataclass
class ToolSpec:
    id: str
    description: str
    effect: Effect
    effect_source: str
    required_permission: str
    trust_class: str
    result_provenance: str
    timeout_ms: int
    queue_class: str
    max_result_bytes: int
    idempotency: dict
    protected_fields: list[str]
    args_schema: dict
    result_schema: dict
    audit: dict
    max_effect_cap: Effect | None = None  # 〔D24〕外部来源/平台硬上限：任何 overlay/skill 只能更低
    field_policies: dict | list = field(default_factory=dict)  # READ 结果字段治理（hidden/masked/aggregate_only）
    concurrency: dict | None = None  # lock_scope: object|tenant|none（空 = 不加锁）
    handler: Callable | None = None  # 组装层注入（api/tool_handlers.py）


@dataclass
class ToolCallContext:
    """一次 run 的工具调用上下文：失败计数/幂等随 run 生灭（拉黑是 run 级不是全局）。"""

    run_id: int
    tenant_id: int
    user_id: int
    permissions: dict[str, list[str]] = field(default_factory=dict)
    caller_tokens: list[str] = field(default_factory=list)
    data_scope: int = 1  # 行级数据范围（1 本人…）：handler 内判定的载体（默认最严）
    skill_max_effect: Effect | None = None  # skill ∩ tool 上限（判定链步骤 2 另一半）
    skill_tools_allow: set[str] | None = None  # skill.tools_allow 非空时的工具白名单（None=未声明，不限制）
    agent_id: str = ""  # B-W01 Agent 能力源：agents.yaml 门禁的查询键（空 = 未启用该源）
    overlay_max: Effect | str | None = None  # 租户/Agent overlay 的 Effect 上限（只降不升，D25）
    overlay_deny_tools: set[str] | None = None  # overlay tighten.tools.deny（只增不减，D25）
    taint: int = 0  # run 级污点（外部内容结果回写；taint≥3 压 AUTO_WRITE）
    data_class: int | None = None  # 本次调用携带数据的密级
    data_class_max: int | None = None  # 载体/端点允许的密级上限
    on_behalf: int | None = None  # run 的 on_behalf（审计列）
    plan_id: int | None = None  # Plan 执行来源（审计列）
    fail_counts: dict[str, int] = field(default_factory=dict)
    blacklisted: set[str] = field(default_factory=set)
    realname: str = ""  # handler 落 creator_name 用真实姓名（缺名兜底「成员{ID}」）


def _agent_capability(agent_id: str) -> Effect | None:
    """B-W01「Agent 能力」源（权威四源之三）：agents.yaml 的 max_effect / status 门禁。

    - agent_id 为空 → None（未启用该源，向后兼容存量调用点）
    - 未登记 agent → FORBIDDEN（AGENT.NOT_REGISTERED——名册外 agent 不存在运行期身份，fail-closed）
    - status ≠ active（planned 等）→ FORBIDDEN（AGENT.NOT_ACTIVE——未首发 agent 不得执行）
    - active → 该 agent 的 max_effect（能力上限，只降不升 cap）
    """
    if not agent_id:
        return None
    from ai.agents_registry import AgentRegistryError, load_agents

    try:
        agents = load_agents()
    except AgentRegistryError:
        return Effect.FORBIDDEN
    for a in agents:
        if a["id"] == agent_id:
            if a["status"] != "active":
                return Effect.FORBIDDEN
            return Effect(a["max_effect"])
    return Effect.FORBIDDEN


def _stricter_cap(a: Effect | str | None, b: Effect | str | None) -> Effect | str | None:
    """两个上限取更严（None = 未启用）。"""
    if a is None:
        return b
    if b is None:
        return a
    ea, eb = (a if isinstance(a, Effect) else Effect(a), b if isinstance(b, Effect) else Effect(b))
    if ea is Effect.FORBIDDEN or eb is Effect.FORBIDDEN:
        return Effect.FORBIDDEN
    return ea if EFFECT_ORDER[ea.value] <= EFFECT_ORDER[eb.value] else eb


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._loaded = False

    def load(self) -> None:
        """从 C-01 契约注册表装载字段面（契约校验由 ai.contracts.load_tool_registry 的 fail-closed 保证）。"""
        if self._loaded:
            return
        for entry in load_tool_registry():
            cap_raw = entry.get("max_effect_cap")
            cap = Effect(cap_raw) if cap_raw else None
            effect = Effect(entry["effect"])
            if cap is not None and EFFECT_ORDER[effect.value] > EFFECT_ORDER[cap.value]:
                raise ToolError(f"{entry['id']} 声明 effect={effect.value} 超过 max_effect_cap={cap.value}")
            spec = ToolSpec(
                id=entry["id"], description=entry["description"],
                effect=effect, effect_source=entry["effect_source"],
                required_permission=entry.get("required_permission", ""),
                trust_class=entry.get("trust_class", "business_record"),
                result_provenance=entry.get("result_provenance", "single"),
                timeout_ms=int(entry.get("timeout_ms", 30000)),
                queue_class=entry.get("queue_class", "interactive"),
                max_result_bytes=int(entry.get("max_result_bytes", 52428800)),
                idempotency=entry.get("idempotency", {}),
                protected_fields=list(entry.get("protected_fields", [])),
                args_schema=entry.get("args_schema", {}),
                result_schema=entry.get("result_schema", {}),
                audit=entry.get("audit", {}),
                max_effect_cap=cap,
                field_policies=entry.get("field_policies") or {},
                concurrency=entry.get("concurrency") or None,
            )
            self._tools[spec.id] = spec
        self._loaded = True

    def register_handler(self, tool_id: str, handler: Callable) -> None:
        self.load()
        if tool_id not in self._tools:
            raise ToolNotFound(f"handler 绑定了未登记工具 {tool_id}（先登记 ToolSpec 再注入实现）")
        self._tools[tool_id].handler = handler

    def get(self, tool_id: str) -> ToolSpec:
        self.load()
        spec = self._tools.get(tool_id)
        if spec is None:
            raise ToolNotFound(f"工具未登记：{tool_id}（v1 已注册集见 tool_registry.yaml）")
        return spec

    def list_specs(self) -> list[dict]:
        self.load()
        return [
            {"id": t.id, "description": t.description, "effect": t.effect.value,
             "effect_source": t.effect_source, "required_permission": t.required_permission,
             "trust_class": t.trust_class, "result_provenance": t.result_provenance,
             "timeout_ms": t.timeout_ms, "queue_class": t.queue_class,
             "max_effect_cap": t.max_effect_cap.value if t.max_effect_cap else None,
             "idempotency": t.idempotency, "args_schema": t.args_schema,
             "field_policies": t.field_policies, "concurrency": t.concurrency,
             "protected_fields": t.protected_fields, "handler_bound": t.handler is not None}
            for t in self._tools.values()
        ]

    # ------------------------------------------------------------- 判定 + 执行

    def decide(self, ctx: ToolCallContext, spec: ToolSpec, *, overlay_max: Effect | str | None = None,
               call_data_class: int | None = None, data_class_max: int | None = None,
               taint: int | None = None, requested_effect: Effect | None = None) -> Decision:
        """调用前判定（B-W01 权威四源完整版）：kernel.declare_effect 四源交集 + overlay 收窄 + 两闸。

        四源：global_forbidden（kernel 内）/ rbac（本处注入 rbac_has 结果）/ agent 能力
        （ctx.agent_id → agents.yaml 的 max_effect 与 status 门禁）/ skill 上限
        （ctx.skill_max_effect——生产侧由 skill_loader 注入，构造点见 copilot/capture/plan）。
        overlay 上限（ctx.overlay_max / 调用点显式传 overlay_max，两者取更严）= D25 运行期收窄；
        overlay.tighten.tools.deny 在 call 入口硬拒（判定链步骤 2）。
        两闸：密级（call_data_class vs data_class_max）与污点（taint≥3 压 AUTO_WRITE）。
        Decision.reason 区分 GLOBAL_FORBIDDEN / PERM_DENIED / AGENT_CAP / AGENT.NOT_ACTIVE /
        SKILL_CAP / OVERLAY_CAP / DATA_CLASS / TAINT_CAP。"""
        if ctx.overlay_deny_tools and spec.id in ctx.overlay_deny_tools:
            return Decision(Effect.FORBIDDEN, "OVERLAY_DENY")
        # 人确认的 Plan 执行：AUTO_WRITE 工具按 CONFIRM_WRITE 请求（人已确认，不再是自动写）；
        # 这样 skill max_effect=CONFIRM_WRITE 的技能仍可执行其声明的 AW 工具（只走人确认路径）。
        requested = requested_effect or spec.effect
        rbac_ok = rbac_has(ctx.permissions, spec.required_permission)
        effective_overlay = _stricter_cap(ctx.overlay_max, overlay_max)
        # ToolSpec.max_effect_cap 是平台硬上限（〔D24〕外部来源永不 AUTO_WRITE）：与 overlay 同样只降不升
        effective_cap = _stricter_cap(effective_overlay, spec.max_effect_cap)
        decision = declare_effect(
            spec.id, requested, rbac_ok=rbac_ok,
            agent_max=_agent_capability(ctx.agent_id),
            skill_max=ctx.skill_max_effect, overlay_max=effective_cap,
            call_data_class=call_data_class if call_data_class is not None else ctx.data_class,
            data_class_max=data_class_max if data_class_max is not None else ctx.data_class_max,
            taint=ctx.taint if taint is None else taint,
        )
        return decision

    async def call(self, ctx: ToolCallContext, tool_id: str, args: dict, *,
                   require_auto_write: bool = False,
                   requested_effect: Effect | None = None) -> dict:
        """执行入口（确认后的确定性执行 / 读工具直查都走这里）。异常契约见模块 docstring。

        require_auto_write=True 用于 L1 自动执行路径：污点/overlay/skill 把 AUTO_WRITE 压到
        CONFIRM_WRITE 时不得绕过人确认直接执行（taint≥3 永不自动写，〔AI27〕/〔D24〕）。
        """
        taint_at_call = int(ctx.taint or 0)
        try:
            spec = self.get(tool_id)
        except ToolNotFound as exc:
            await self._audit_call(ctx, tool_id, None, tool_id, "not_registered",
                                   args=args, declared="UNKNOWN", decided="FORBIDDEN",
                                   error_code=exc.code)
            raise
        if tool_id in ctx.blacklisted:
            await self._audit_call(ctx, tool_id, spec, tool_id, "blacklisted",
                                   args=args, declared=spec.effect.value, decided="FORBIDDEN")
            raise ToolBlacklisted(f"工具 {tool_id} 本次运行连续失败已达 {CONSECUTIVE_FAIL_LIMIT} 次，已拉黑（P1）")
        # skill.tools_allow 非空 = 显式白名单（空列表沿用历史语义「未声明工具限制」，
        # 避免把 READ 技能/空声明技能误伤；白名单一旦声明，越界调用即拒）。
        if ctx.skill_tools_allow and tool_id not in ctx.skill_tools_allow:
            await self._audit_call(ctx, tool_id, spec, tool_id, "denied",
                                   args=args, declared=spec.effect.value, decided="FORBIDDEN")
            raise ToolPermDenied(
                f"{tool_id} 不在 skill tools_allow 内（SKILL.TOOL_NOT_ALLOWED；不重试）")

        decision = self.decide(ctx, spec, taint=taint_at_call, requested_effect=requested_effect)
        if not decision.allowed or decision.effect is Effect.FORBIDDEN:
            await self._audit_call(ctx, tool_id, spec, tool_id, "denied",
                                   args=args, declared=spec.effect.value,
                                   decided=decision.effect.value, error_code=decision.reason)
            raise ToolPermDenied(f"{tool_id} 被拒：{decision.reason}（不重试；这是治理的正确行为）")
        if require_auto_write and decision.effect is not Effect.AUTO_WRITE:
            # taint/overlay/skill 把 AUTO_WRITE 压档 → 不自动执行，回落到 Plan 提案（人确认）
            await self._audit_call(ctx, tool_id, spec, tool_id, "denied",
                                   args=args, declared=spec.effect.value,
                                   decided=decision.effect.value,
                                   error_code=decision.reason or "AUTO_WRITE_REQUIRED")
            raise ToolPermDenied(
                f"{tool_id} 当前定级为 {decision.effect.value}（{decision.reason or '需人工确认'}），"
                "不得自动执行（不重试）")

        try:
            args = self._normalize_args(spec, args)
            self._validate_args(spec, args)
        except ToolBadArgs as exc:
            await self._audit_call(ctx, tool_id, spec, tool_id, "bad_args",
                                   args=args, declared=spec.effect.value,
                                   decided=decision.effect.value, error_code=exc.code)
            raise

        if spec.handler is None:
            await self._audit_call(ctx, tool_id, spec, tool_id, "upstream_error",
                                   args=args, declared=spec.effect.value,
                                   decided=decision.effect.value, error_code="TOOL.NO_HANDLER")
            raise ToolUpstream(f"工具 {tool_id} 无 handler（组装层未注入实现）")

        # 幂等（写档）：run_id+tool+args_hash，Valkey 快路径 + DB 持久账本（唯一键防并发双写）
        idem_key = None
        if spec.effect in WRITE_EFFECTS and spec.idempotency.get("key"):
            args_hash = hashlib.sha256(json.dumps(args, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:32]
            idem_key = f"ai:tool:idem:{ctx.run_id}:{tool_id}:{args_hash}"
            try:
                cached = await get_valkey().get(idem_key)
                if cached:
                    result = json.loads(cached)
                    result["replayed"] = True
                    await self._audit_call(ctx, tool_id, spec, tool_id, "replayed",
                                           args=args, declared=spec.effect.value,
                                           decided=decision.effect.value, result=result,
                                           idem_key=idem_key)
                    return result
            except Exception as exc:  # 缓存不可用 → DB 账本兜底；不因缓存故障误拒写
                await log.awarning("idempotency cache check failed", tool=tool_id, error=str(exc))
            try:
                prior = await self._idem_reserve(ctx, idem_key, tool_id, args_hash)
            except ToolBusy:
                await self._audit_call(ctx, tool_id, spec, tool_id, "denied",
                                       args=args, declared=spec.effect.value,
                                       decided=decision.effect.value, error_code=ToolBusy.code,
                                       idem_key=idem_key)
                raise
            except Exception as exc:  # DB 不可用：降级为 Valkey 语义（告警，不阻断执行）
                await log.awarning("idempotency db unavailable", tool=tool_id, error=str(exc))
                prior = None
            if prior is not None:
                prior["replayed"] = True
                try:
                    await get_valkey().set(idem_key, json.dumps(prior, ensure_ascii=False, default=str),
                                           ex=IDEM_TTL_SECONDS)
                except Exception:
                    pass
                await self._audit_call(ctx, tool_id, spec, tool_id, "replayed",
                                       args=args, declared=spec.effect.value,
                                       decided=decision.effect.value, result=prior,
                                       idem_key=idem_key)
                return prior

        handler_succeeded = False
        try:
            async with self._concurrency_lock(ctx, spec, args):
                try:
                    result = await asyncio.wait_for(spec.handler(ctx, args), timeout=spec.timeout_ms / 1000)
                except asyncio.TimeoutError as exc:
                    self._count_failure(ctx, tool_id)
                    await self._audit_call(ctx, tool_id, spec, tool_id, "timeout",
                                           args=args, declared=spec.effect.value,
                                           decided=decision.effect.value, error_code=ToolTimeout.code,
                                           idem_key=idem_key)
                    raise ToolTimeout(f"工具 {tool_id} 超时（>{spec.timeout_ms}ms，TOOLS §4）") from exc
                except ToolPermDenied as exc:
                    await self._audit_call(ctx, tool_id, spec, tool_id, "denied",
                                           args=args, declared=spec.effect.value,
                                           decided=decision.effect.value, error_code=exc.code,
                                           idem_key=idem_key)
                    raise  # 权限拒绝不计失败、不拉黑、不重试（§4.3：正确行为）
                except (ToolBadArgs, ToolNotFound) as exc:
                    await self._audit_call(ctx, tool_id, spec, tool_id, "bad_args",
                                           args=args, declared=spec.effect.value,
                                           decided=decision.effect.value, error_code=exc.code,
                                           idem_key=idem_key)
                    raise  # 调用方构造错误，不计入工具故障
                except ToolError as exc:
                    self._count_failure(ctx, tool_id)
                    await self._audit_call(ctx, tool_id, spec, tool_id, "upstream_error",
                                           args=args, declared=spec.effect.value,
                                           decided=decision.effect.value, error_code=exc.code,
                                           idem_key=idem_key)
                    raise
                except Exception as exc:
                    self._count_failure(ctx, tool_id)
                    await self._audit_call(ctx, tool_id, spec, tool_id, "upstream_error",
                                           args=args, declared=spec.effect.value,
                                           decided=decision.effect.value, error_code=ToolUpstream.code,
                                           idem_key=idem_key)
                    raise ToolUpstream(f"工具 {tool_id} 执行失败：{exc}") from exc

                if not isinstance(result, dict):
                    result = {"result": result}
                handler_succeeded = True
                # 污点回写（TOOLS §6.3 R3）：外部内容/混合来源的 taint 随 run 传播，后续调用由 kernel 压档
                try:
                    ctx.taint = max(int(ctx.taint or 0), int(result.get("taint") or 0))
                except (TypeError, ValueError):
                    pass
                # READ 字段治理（D4）：hidden/masked/aggregate_only 在结果出口统一执行
                result = self._apply_field_policies(spec, result)
                result = self._spill_large_result(ctx, spec, result)
                if idem_key:
                    try:
                        await self._idem_complete(ctx, idem_key, result)
                    except Exception as exc:
                        await log.awarning("idempotency db complete failed", tool=tool_id, error=str(exc))
                    try:
                        await get_valkey().set(idem_key, json.dumps(result, ensure_ascii=False, default=str),
                                               ex=IDEM_TTL_SECONDS)
                    except Exception:
                        pass
                await self._audit_call(ctx, tool_id, spec, tool_id, "executed",
                                       args=args, declared=spec.effect.value,
                                       decided=decision.effect.value, result=result,
                                       idem_key=idem_key)
                log.info("tool call", tool=tool_id, run=ctx.run_id, tenant=ctx.tenant_id,
                         effect_declared=spec.effect.value, effect_decided=decision.effect.value,
                         taint=ctx.taint)
                return result
        except ToolBusy as exc:
            await self._audit_call(ctx, tool_id, spec, tool_id, "denied",
                                   args=args, declared=spec.effect.value,
                                   decided=decision.effect.value, error_code=exc.code,
                                   idem_key=idem_key)
            raise
        finally:
            # 只有「未成功执行」才释放幂等占坑；handler 已成功但回填失败时保留 running，
            # 宁可短暂拒绝重试，也不允许重复副作用（stale 5 分钟后可恢复）。
            if idem_key and not handler_succeeded:
                try:
                    await self._idem_release(ctx, idem_key)
                except Exception as exc:
                    await log.awarning("idempotency release failed", tool=tool_id, error=str(exc))

    # ------------------------------------------------------------- 幂等（DB 持久账本）

    async def _idem_reserve(self, ctx: ToolCallContext, idem_key: str, tool_id: str,
                            args_hash: str) -> dict | None:
        """占用幂等键：成功占坑返回 None；已有 completed 结果返回结果；执行中则短暂等待。

        - 唯一约束 (tenant_id, idem_key) 是并发双写的最终闸门；
        - failed / 过期 / running 超过 5 分钟（进程崩溃残留）的行先清理，允许重试；
        - 等待超时抛 ToolBusy（可重试，不是故障）。
        """
        from sqlalchemy import text as _t

        from infra.db import tenant_session as _ts
        from infra.snowflake import new_id as _nid

        async with _ts(ctx.tenant_id) as s:
            # 顺手清理本租户过期行（24h TTL；避免幂等账本无限增长）
            await s.execute(_t(
                "DELETE FROM ai_tool_idempotency WHERE tenant_id = :t AND expires_at < now()"),
                {"t": ctx.tenant_id})
            await s.execute(_t(
                "DELETE FROM ai_tool_idempotency WHERE tenant_id = :t AND idem_key = :k "
                "AND (expires_at < now() OR state = 'failed' "
                "OR (state = 'running' AND created_at < now() - interval '5 minutes'))"),
                {"t": ctx.tenant_id, "k": idem_key})
            inserted = (await s.execute(_t(
                "INSERT INTO ai_tool_idempotency (id, tenant_id, idem_key, run_id, tool, "
                "args_digest, state, expires_at) VALUES (:id, :t, :k, :r, :tool, :d, 'running', "
                "now() + interval '24 hours') ON CONFLICT (tenant_id, idem_key) DO NOTHING "
                "RETURNING id"),
                {"id": _nid(), "t": ctx.tenant_id, "k": idem_key, "r": ctx.run_id,
                 "tool": tool_id, "d": args_hash})).first()
            if inserted is not None:
                await s.commit()
                return None
            for _ in range(50):  # 最多等 5s；正常并发调用会在工具超时内完成
                row = (await s.execute(_t(
                    "SELECT state, result FROM ai_tool_idempotency "
                    "WHERE tenant_id = :t AND idem_key = :k"),
                    {"t": ctx.tenant_id, "k": idem_key})).mappings().first()
                if row and row["state"] == "completed":
                    out = dict(row["result"] or {})
                    await s.commit()
                    return out
                if not row or row["state"] == "failed":
                    break  # 对端已释放/失败：让调用方重试（不抢跑，避免双写）
                await asyncio.sleep(0.1)
            await s.rollback()
        raise ToolBusy(f"幂等键 {idem_key} 正在执行中（请稍后重试；不重复执行）")

    async def _idem_complete(self, ctx: ToolCallContext, idem_key: str, result: dict) -> None:
        from sqlalchemy import text as _t

        from infra.db import tenant_session as _ts

        async with _ts(ctx.tenant_id) as s:
            await s.execute(_t(
                "UPDATE ai_tool_idempotency SET state = 'completed', result = CAST(:r AS jsonb), "
                "completed_at = now() WHERE tenant_id = :t AND idem_key = :k"),
                {"t": ctx.tenant_id, "k": idem_key,
                 "r": json.dumps(result, ensure_ascii=False, default=str)})
            await s.commit()

    async def _idem_release(self, ctx: ToolCallContext, idem_key: str) -> None:
        from sqlalchemy import text as _t

        from infra.db import tenant_session as _ts

        async with _ts(ctx.tenant_id) as s:
            await s.execute(_t(
                "DELETE FROM ai_tool_idempotency "
                "WHERE tenant_id = :t AND idem_key = :k AND state = 'running'"),
                {"t": ctx.tenant_id, "k": idem_key})
            await s.commit()

    # ------------------------------------------------------------- 并发锁（object/tenant）

    @staticmethod
    def _lock_key(ctx: ToolCallContext, spec: ToolSpec, args: dict) -> str:
        cfg = spec.concurrency or {}
        scope = str(cfg.get("lock_scope") or "none")
        if scope == "tenant":
            target = f"tenant:{ctx.tenant_id}"
        else:
            target = ""
            for key in ("opp_id", "lead_id", "customer_id", "task_id", "contract_id",
                        "invoice_id", "receivable_id", "instance_id", "request_id",
                        "report_id", "activity_type_id", "obj_id", "id"):
                value = args.get(key)
                if value not in (None, ""):
                    target = f"{key}:{value}"
                    break
            if not target:
                digest = hashlib.sha256(json.dumps(
                    args, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]
                target = f"args:{digest}"
        return f"ai:tool:lock:{scope}:{ctx.tenant_id}:{spec.id}:{target}"

    @asynccontextmanager
    async def _concurrency_lock(self, ctx: ToolCallContext, spec: ToolSpec, args: dict):
        """按 ToolSpec.concurrency.lock_scope 取 Valkey 分布式锁；后端不可用则降级放行（告警）。"""
        cfg = spec.concurrency or {}
        scope = str(cfg.get("lock_scope") or "none")
        if scope in ("", "none") or not cfg:
            yield
            return
        key = self._lock_key(ctx, spec, args)
        token = uuid4().hex
        ttl = max(5, int(spec.timeout_ms / 1000) + 5)
        try:
            client = get_valkey()
            wait_ms = max(0, min(int(cfg.get("wait_ms", 2000)), 5000))
            attempts = max(1, wait_ms // 100)
            acquired = False
            for _ in range(attempts):
                acquired = await client.set(key, token, nx=True, ex=ttl)
                if acquired:
                    break
                await asyncio.sleep(0.1)
            if not acquired:
                raise ToolBusy(f"工具 {spec.id} 的对象/租户锁被占用（{key}）")
        except ToolBusy:
            raise
        except Exception as exc:  # 锁后端不可用：告警后放行（DB 幂等账本仍防重复写）
            await log.awarning("concurrency lock degraded", tool=spec.id, error=str(exc))
            yield
            return
        try:
            yield
        finally:
            try:
                await client.eval(
                    "if redis.call('get', KEYS[1]) == ARGV[1] then "
                    "return redis.call('del', KEYS[1]) else return 0 end",
                    1, key, token)
            except Exception:
                try:
                    await client.delete(key)
                except Exception:
                    pass

    # ------------------------------------------------------------- READ 字段治理（D4）

    @staticmethod
    def _field_policy_items(policies: dict | list) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        if isinstance(policies, dict):
            out = [(str(k), str(v)) for k, v in policies.items()]
        elif isinstance(policies, list):
            for item in policies:
                if isinstance(item, dict) and item.get("field"):
                    out.append((str(item["field"]),
                                str(item.get("policy") or item.get("action") or "visible")))
        return out

    @staticmethod
    def _mask_number(value: float) -> float:
        if value == 0:
            return 0.0
        digits = max(1, 10 ** max(0, int(math.log10(abs(value))) - 1))
        return float(math.floor(value / digits) * digits) if digits > 1 else float(value)

    @classmethod
    def _mask_field_value(cls, value: Any, policy: str) -> Any:
        if policy == "visible":
            return value
        if policy == "hidden":
            return _HIDDEN
        if policy == "aggregate_only":
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return cls._mask_number(float(value))
            return "已聚合"
        # masked
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return cls._mask_number(float(value))
        if isinstance(value, str):
            return f"{value[0]}***{value[-1]}" if len(value) > 2 else "***"
        return "***"

    @classmethod
    def _apply_field_policies(cls, spec: ToolSpec, result: dict) -> dict:
        """READ 结果字段策略：支持 dict{field: policy} 与 list[{field, policy}]。"""
        if spec.effect is not Effect.READ:
            return result
        policies = cls._field_policy_items(spec.field_policies or {})
        if not policies:
            return result

        def _apply_map(row: dict) -> None:
            for field, policy in policies:
                if field not in row or policy == "visible":
                    continue
                masked = cls._mask_field_value(row[field], policy)
                if masked is _HIDDEN:
                    row.pop(field, None)
                else:
                    row[field] = masked

        if isinstance(result, dict):
            _apply_map(result)
            for container in ("items", "rows", "hits"):
                rows = result.get(container)
                if isinstance(rows, list):
                    for item in rows:
                        if isinstance(item, dict):
                            _apply_map(item)
        return result

    def _count_failure(self, ctx: ToolCallContext, tool_id: str) -> None:
        n = ctx.fail_counts.get(tool_id, 0) + 1
        ctx.fail_counts[tool_id] = n
        if n >= CONSECUTIVE_FAIL_LIMIT:
            ctx.blacklisted.add(tool_id)
            # 同步方法（call 的异常路径调用）：用同步 warning——awarning 返回 coroutine，
            # 不 await 即丢日志（OPS §4.2 P1 告警静默丢失）
            log.warning(f"P1 tool blacklisted for run: {tool_id} failed {n}x", run=ctx.run_id, tenant=ctx.tenant_id)

    # ------------------------------------------------------------- 参数归一 + 校验

    @staticmethod
    def _normalize_args(spec: ToolSpec, args: dict) -> dict:
        """可逆/无损归一（LLM 常见形态 → schema 类型）：不改变语义，只消除表示差异。

        - 整数声明收到 "123" → 123（模型常把 id 写成字符串）
        - 字符串 ID 字段收到 123 → "123"（*_id / id 为不透明标识，不加数值语义）
        - number 收到数字串 → float；boolean 收到 "true"/"false" → bool
        其余类型不转换，交给 _validate_args fail-closed。
        """
        if not isinstance(args, dict):
            raise ToolBadArgs(f"{spec.id} 参数必须是对象")
        props = (spec.args_schema or {}).get("properties", {}) or {}
        out = dict(args)
        for key, value in list(out.items()):
            prop = props.get(key) or {}
            expected = prop.get("type")
            if isinstance(expected, list):
                # 多类型声明（如 [string, integer]）：仅在已满足其一时保留原值
                continue
            if expected == "integer" and isinstance(value, str):
                text = value.strip()
                if text.lstrip("+-").isdigit():
                    out[key] = int(text)
            elif expected == "number" and isinstance(value, str):
                try:
                    out[key] = float(value)
                except ValueError:
                    pass
            elif expected == "boolean" and isinstance(value, str):
                lowered = value.strip().lower()
                if lowered in ("true", "false"):
                    out[key] = lowered == "true"
            elif expected == "string" and isinstance(value, (int, float)) and not isinstance(value, bool):
                if key == "id" or key.endswith("_id"):
                    out[key] = str(value)
        return out

    @staticmethod
    def _matches_type(value: Any, expected: Any) -> bool:
        if isinstance(expected, list):
            return any(ToolRegistry._matches_type(value, item) for item in expected)
        if expected == "string":
            return isinstance(value, str)
        if expected == "integer":
            return isinstance(value, int) and not isinstance(value, bool)
        if expected == "number":
            return isinstance(value, (int, float)) and not isinstance(value, bool)
        if expected == "boolean":
            return isinstance(value, bool)
        if expected == "object":
            return isinstance(value, dict)
        if expected == "array":
            return isinstance(value, list)
        return True

    @staticmethod
    def _validate_args(spec: ToolSpec, args: dict) -> None:
        required = (spec.args_schema or {}).get("required", []) or []
        missing = [k for k in required if k not in args or args[k] in (None, "")]
        if missing:
            raise ToolBadArgs(f"{spec.id} 参数缺失：{missing}（回执含可读缺失清单）")
        props = (spec.args_schema or {}).get("properties", {}) or {}
        for k, v in args.items():
            if k not in props:
                raise ToolBadArgs(f"{spec.id} 未知参数 {k}（schema 之外的参数不接受）")
            if v is None or v == "":  # 可选字段的空值等价于未提供（required 已在上面拦截）
                continue
            expected = (props[k] or {}).get("type")
            if expected is not None and not ToolRegistry._matches_type(v, expected):
                raise ToolBadArgs(
                    f"{spec.id} 参数 {k} 类型非法（期望 {expected}，实际 {type(v).__name__}）")

    # ------------------------------------------------------------- 大结果 + 审计

    @staticmethod
    def _spill_large_result(ctx: ToolCallContext, spec: ToolSpec, result: dict) -> dict:
        """>max_result_bytes 或 >50k 字符落盘给摘要+引用（不截断，TOOLS §6.4）；
        上下文只拿结构化摘要 + file_ref，避免把全量结果灌进模型上下文。"""
        dumped = json.dumps(result, ensure_ascii=False, default=str)
        if len(dumped) <= MAX_RESULT_CHARS and len(dumped.encode("utf-8")) <= spec.max_result_bytes:
            return result
        settings = get_settings()
        # normpath：配置里的目录可能使用正斜杠，与 os.path.join 的平台分隔符混用会让
        # file_ref 出现 var/large_results\1\... 形态（跨平台断言与运维脚本按前缀匹配失败）
        d = os.path.normpath(os.path.join(settings.large_results_dir, str(ctx.tenant_id),
                                          time.strftime("%Y%m%d")))
        os.makedirs(d, exist_ok=True)
        ref = hashlib.sha256(dumped.encode()).hexdigest()[:24]
        path = os.path.join(d, f"{spec.id.replace('.', '_')}_{ref}.json")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(dumped)
        except OSError as exc:  # 落盘失败退化为摘要+错误说明，绝不整包回传撑爆上下文
            log.warning("large result spill failed", tool=spec.id, error=str(exc))
            return {"truncated": True, "summary": dumped[:MAX_RESULT_SUMMARY_CHARS], "spill_error": str(exc)}
        return {
            "truncated": True,
            "summary": dumped[:MAX_RESULT_SUMMARY_CHARS],
            "file_ref": path,
            "chars": len(dumped),
        }

    async def _audit_call(self, ctx: ToolCallContext, tool_id: str, spec: ToolSpec | None,
                          log_tool_id: str, verdict: str, *, args: dict | None = None,
                          declared: str | None = None, decided: str | None = None,
                          result: dict | None = None, error_code: str | None = None,
                          idem_key: str | None = None) -> None:
        """tool_call_log 每次调用一行（含拒绝/失败；B-G04）。审计写失败只告警，不改调用语义。"""
        try:
            from infra.db import tenant_session as _ts
            from infra.snowflake import new_id as _nid

            from sqlalchemy import text as _sa_text

            def _digest(value) -> str | None:
                if value is None:
                    return None
                try:
                    packed = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
                except (TypeError, ValueError):
                    return None
                return hashlib.sha256(packed[:65536].encode("utf-8")).hexdigest()

            token_digest = hashlib.sha256(
                json.dumps(sorted(ctx.caller_tokens), ensure_ascii=False).encode()).hexdigest()
            async with _ts(ctx.tenant_id) as ls:
                sandbox = False
                try:
                    from ai.evals.sandbox import current_connector, is_sandbox

                    sandbox = is_sandbox()
                except Exception:
                    sandbox = False
                if sandbox:
                    # 评测沙箱：写影子表；外部工具记 mock 意图（不真出站，AI_EVAL §7.2/§7.3）
                    await ls.execute(_sa_text(
                        "INSERT INTO shadow_tool_call_log (id, tenant_id, run_id, eval_run_id, "
                        "tool, tool_version, effect_declared, effect_decided, taint_at_call, "
                        "data_class_max, verdict, decided_by, plan_id, idempotency_key, "
                        "after, created_at) "
                        "VALUES (:id, :t, :r, :er, :tool, 'v1', :ed, :ec, :taint, :dcm, "
                        ":verdict, :db, :pid, :idem, CAST(:after AS jsonb), now())"),
                        {"id": _nid(), "t": ctx.tenant_id, "r": ctx.run_id,
                         "er": ctx.run_id, "tool": log_tool_id,
                         "ed": declared or (spec.effect.value if spec else "UNKNOWN"),
                         "ec": decided or (spec.effect.value if spec else None),
                         "taint": int(ctx.taint or 0), "dcm": ctx.data_class_max,
                         "verdict": verdict, "db": ctx.user_id, "pid": ctx.plan_id,
                         "idem": idem_key,
                         "after": json.dumps({"error_code": error_code} if error_code else {},
                                             ensure_ascii=False)})
                    connector = current_connector()
                    if connector is not None and log_tool_id in {
                            "web.fetch", "mcp.call", "shell.exec", "connector.http"}:
                        from urllib.parse import urlparse

                        target = str((args or {}).get("url") or (args or {}).get("endpoint")
                                     or (args or {}).get("host") or "")
                        connector.record(run_id=int(ctx.run_id or 0),
                                         target_host=urlparse(target).hostname or target,
                                         intent=log_tool_id)
                    await ls.commit()
                    return
                # AI_SECURITY §8.1：tool_call_log 与 sys_audit_log 各自成链（此前表无
                # prev_hash/row_hash/seq，设计写了「同套列」但实现只有普通插入）。
                from infra.audit_chain import chain_header, row_hash as _row_hash

                log_id = _nid()
                after_obj = {"error_code": error_code} if error_code else {}
                effect_declared = declared or (spec.effect.value if spec else "UNKNOWN")
                effect_decided = decided or (spec.effect.value if spec else None)
                input_digest, result_digest = _digest(args), _digest(result)
                seq, prev = await chain_header(ls, "tool_call_log", ctx.tenant_id)
                payload = {
                    "id": log_id, "tenant_id": ctx.tenant_id, "run_id": ctx.run_id,
                    "tool": log_tool_id, "tool_version": "v1",
                    "effect_declared": effect_declared, "effect_decided": effect_decided,
                    "effect_source": spec.effect_source if spec else None,
                    "on_behalf": ctx.on_behalf, "caller_tokens_digest": token_digest,
                    "data_class_max": ctx.data_class_max, "taint_at_call": int(ctx.taint or 0),
                    "input_digest": input_digest, "result_digest": result_digest,
                    "verdict": verdict, "decided_by": ctx.user_id, "plan_id": ctx.plan_id,
                    "idempotency_key": idem_key, "after": after_obj, "seq": seq,
                }
                rh = _row_hash(prev, payload)
                await ls.execute(_sa_text(
                    "INSERT INTO tool_call_log (id, tenant_id, run_id, tool, tool_version, "
                    "effect_declared, effect_decided, effect_source, on_behalf, caller_tokens_digest, "
                    "data_class_max, taint_at_call, input_digest, result_digest, verdict, "
                    "decided_by, plan_id, idempotency_key, after, created_at, prev_hash, row_hash, seq) "
                    "VALUES (:id, :t, :r, :tool, 'v1', :ed, :ec, :es, :ob, :ctd, :dcm, :taint, "
                    ":idig, :rdig, :verdict, :db, :pid, :idem, CAST(:after AS jsonb), now(), "
                    ":ph, :rh, :sq)"),
                    {"id": log_id, "t": ctx.tenant_id, "r": ctx.run_id, "tool": log_tool_id,
                     "ed": effect_declared, "ec": effect_decided,
                     "es": spec.effect_source if spec else None, "ob": ctx.on_behalf,
                     "ctd": token_digest, "dcm": ctx.data_class_max, "taint": int(ctx.taint or 0),
                     "idig": input_digest, "rdig": result_digest, "verdict": verdict,
                     "db": ctx.user_id, "pid": ctx.plan_id, "idem": idem_key,
                     "after": json.dumps(after_obj, ensure_ascii=False),
                     "ph": prev, "rh": rh, "sq": seq})
                await ls.commit()
        except Exception as exc:
            log.warning("tool_call_log write failed", tool=tool_id, verdict=verdict, error=str(exc))


_registry: ToolRegistry | None = None


def get_registry() -> ToolRegistry:
    global _registry
    if _registry is None:
        _registry = ToolRegistry()
    return _registry
