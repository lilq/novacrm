"""Tool Registry + 执行器（I4；ToolSpec v2 全字段生效 + 运行期契约，ITERATIONS §7 / TOOLS §4/§8.3 / CONTRACTS §3.5）。

契约逐项（全部可被用例覆盖——I4 验收句）：
  - 注册校验：未登记工具 → TOOL.NOT_REGISTERED（未知即拒，fail-closed）
  - Effect 定级：kernel.declare_effect（global_forbidden 取最小）；FORBIDDEN → ToolPermDenied **不重试**，
    产出「受限说明」（正确行为不是故障，AI_DESIGN §4.3）
  - 功能权限：rbac.has(principal.permissions ∩ required_permission)（判定链步骤 2 的权限源，I4 拆分独立）
  - 超时：工具默认 30s（asyncio.wait_for）→ TOOL.TIMEOUT 可解释错误
  - 连续失败：同工具连续 5 次失败 → 本次 run 拉黑（TOOL.BLACKLISTED）+ P1 告警日志
  - 幂等：键 run_id+tool+args_hash（Gateway 生成语义），valkey 持久 24h；重放不产生第二条写
  - 大结果：>50k 字符落盘（var/large_results），只回摘要 + file_ref（不截断）
  - args 校验：args_schema.required 缺失 → TOOL.BAD_ARGS 可读回执

依赖方向：本模块只 import ai./infra.；业务 handler 由 api 组装层注入（ai/ 禁 import modules，G0-2）。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ai.contracts import EFFECT_ORDER, load_tool_registry
from ai.policy.kernel import Decision, Effect, declare_effect
from ai.policy.rbac import has as rbac_has
from infra.cache import get_valkey
from infra.config import get_settings
from infra.log import get_logger

log = get_logger("ai.tools")

MAX_RESULT_CHARS = 50_000          # 工具结果 >50k 字符落盘（AI_DESIGN §9-5）
MAX_RESULT_SUMMARY_CHARS = 600
CONSECUTIVE_FAIL_LIMIT = 5          # 同工具连续 5 次失败 → 本次 run 拉黑（TOOLS §8.3）
IDEM_TTL_SECONDS = 24 * 3600        # 幂等持久 24h（GATE-1 G1-6 口径）
WRITE_EFFECTS = {Effect.AUTO_WRITE, Effect.CONFIRM_WRITE}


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


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._loaded = False

    def load(self) -> None:
        """从 C-01 契约注册表装载字段面（契约校验由 ai.contracts.load_tool_registry 的 fail-closed 保证）。"""
        if self._loaded:
            return
        for entry in load_tool_registry():
            spec = ToolSpec(
                id=entry["id"], description=entry["description"],
                effect=Effect(entry["effect"]), effect_source=entry["effect_source"],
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
             "idempotency": t.idempotency, "args_schema": t.args_schema,
             "protected_fields": t.protected_fields, "handler_bound": t.handler is not None}
            for t in self._tools.values()
        ]

    # ------------------------------------------------------------- 判定 + 执行

    def decide(self, ctx: ToolCallContext, spec: ToolSpec, *, overlay_max: Effect | str | None = None,
               call_data_class: int | None = None, data_class_max: int | None = None,
               taint: int = 0) -> Decision:
        """调用前判定（B-W01 权威四源完整版）：kernel.declare_effect 四源交集 + overlay 收窄 + 两闸。

        四源：global_forbidden（kernel 内）/ rbac（本处注入 rbac_has 结果）/ agent 能力
        （ctx.agent_id → agents.yaml 的 max_effect 与 status 门禁）/ skill 上限
        （ctx.skill_max_effect——生产侧由 skill_loader 注入，构造点见 copilot/capture/plan）。
        overlay 上限（调用点查 effective_overlay 后传 overlay_max）= D25 运行期收窄。
        两闸：密级（call_data_class vs data_class_max）与污点（taint≥3 压 AUTO_WRITE）。
        Decision.reason 区分 GLOBAL_FORBIDDEN / PERM_DENIED / AGENT_CAP / AGENT.NOT_ACTIVE /
        SKILL_CAP / OVERLAY_CAP / DATA_CLASS / TAINT_CAP。"""
        requested = spec.effect
        rbac_ok = rbac_has(ctx.permissions, spec.required_permission)
        return declare_effect(spec.id, requested, rbac_ok=rbac_ok,
                              agent_max=_agent_capability(ctx.agent_id),
                              skill_max=ctx.skill_max_effect, overlay_max=overlay_max,
                              call_data_class=call_data_class, data_class_max=data_class_max,
                              taint=taint)

    async def call(self, ctx: ToolCallContext, tool_id: str, args: dict) -> dict:
        """执行入口（确认后的确定性执行 / 读工具直查都走这里）。异常契约见模块 docstring。"""
        spec = self.get(tool_id)
        if tool_id in ctx.blacklisted:
            raise ToolBlacklisted(f"工具 {tool_id} 本次运行连续失败已达 {CONSECUTIVE_FAIL_LIMIT} 次，已拉黑（P1）")
        # skill.tools_allow 非空 = 显式白名单（空列表沿用历史语义「未声明工具限制」，
        # 避免把 READ 技能/空声明技能误伤；白名单一旦声明，越界调用即拒）。
        if ctx.skill_tools_allow and tool_id not in ctx.skill_tools_allow:
            raise ToolPermDenied(
                f"{tool_id} 不在 skill tools_allow 内（SKILL.TOOL_NOT_ALLOWED；不重试）")

        decision = self.decide(ctx, spec)
        if not decision.allowed or decision.effect is Effect.FORBIDDEN:
            raise ToolPermDenied(f"{tool_id} 被拒：{decision.reason}（不重试；这是治理的正确行为）")

        self._validate_args(spec, args)

        # 幂等（写档）：run_id+tool+args_hash，24h；重放返回首结果 + replayed 标记
        idem_key = None
        if spec.effect in WRITE_EFFECTS and spec.idempotency.get("key"):
            args_hash = hashlib.sha256(json.dumps(args, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:32]
            idem_key = f"ai:tool:idem:{ctx.run_id}:{tool_id}:{args_hash}"
            try:
                cached = await get_valkey().get(idem_key)
                if cached:
                    result = json.loads(cached)
                    result["replayed"] = True
                    return result
            except Exception as exc:  # 缓存不可用 → 宁可多跑一次也不误拒写（幂等是保护不是闸）
                await log.awarning("idempotency check failed", tool=tool_id, error=str(exc))

        if spec.handler is None:
            raise ToolUpstream(f"工具 {tool_id} 无 handler（组装层未注入实现）")

        try:
            result = await asyncio.wait_for(spec.handler(ctx, args), timeout=spec.timeout_ms / 1000)
        except asyncio.TimeoutError as exc:
            self._count_failure(ctx, tool_id)
            raise ToolTimeout(f"工具 {tool_id} 超时（>{spec.timeout_ms}ms，TOOLS §4）") from exc
        except ToolPermDenied:
            raise  # 权限拒绝不计失败、不拉黑、不重试（§4.3：正确行为）
        except (ToolBadArgs, ToolNotFound):
            raise  # 调用方构造错误，不计入工具故障
        except Exception as exc:
            self._count_failure(ctx, tool_id)
            raise ToolUpstream(f"工具 {tool_id} 执行失败：{exc}") from exc

        if not isinstance(result, dict):
            result = {"result": result}
        result = self._spill_large_result(tool_id, result)
        if idem_key:
            try:
                await get_valkey().set(idem_key, json.dumps(result, ensure_ascii=False, default=str), ex=IDEM_TTL_SECONDS)
            except Exception:
                pass
        # 记账面（B-G04 落表）：tool_call_log 一行（effect_declared vs effect_decided 两列并记 N4；
        # input/result 只落摘要哈希——取证可对照，不落业务明文）
        try:
            from infra.db import tenant_session as _ts
            from infra.snowflake import new_id as _nid
            import hashlib as _hl

            from sqlalchemy import text as _sa_text

            async with _ts(ctx.tenant_id) as ls:
                await ls.execute(_sa_text(
                    "INSERT INTO tool_call_log (id, tenant_id, run_id, tool, tool_version, "
                    "effect_declared, effect_decided, effect_source, on_behalf, caller_tokens_digest, "
                    "data_class_max, taint_at_call, input_digest, result_digest, verdict, created_at) "
                    "VALUES (:id, :t, :r, :tool, 'v1', :ed, :ec, :es, :ob, :ctd, :dcm, :taint, "
                    ":idig, :rdig, 'executed', now())"),
                    {"id": _nid(), "t": ctx.tenant_id, "r": ctx.run_id, "tool": tool_id,
                     "ed": spec.effect.value, "ec": decision.effect.value,
                     "es": spec.effect_source, "ob": None,
                     "ctd": _hl.sha256(json.dumps(sorted(ctx.caller_tokens), ensure_ascii=False).encode()).hexdigest(),
                     "dcm": None, "taint": 0,
                     "idig": _hl.sha256(json.dumps(args, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest(),
                     "rdig": _hl.sha256(json.dumps(result, ensure_ascii=False, sort_keys=True, default=str).encode()[:65536]).hexdigest()})
                await ls.commit()
        except Exception as exc:
            log.awarning("tool_call_log write failed", tool=tool_id, error=str(exc))
        log.info("tool call", tool=tool_id, run=ctx.run_id, tenant=ctx.tenant_id,
                 effect_declared=spec.effect.value, effect_decided=decision.effect.value)
        return result

    def _count_failure(self, ctx: ToolCallContext, tool_id: str) -> None:
        n = ctx.fail_counts.get(tool_id, 0) + 1
        ctx.fail_counts[tool_id] = n
        if n >= CONSECUTIVE_FAIL_LIMIT:
            ctx.blacklisted.add(tool_id)
            # 同步方法（call 的异常路径调用）：用同步 warning——awarning 返回 coroutine，
            # 不 await 即丢日志（OPS §4.2 P1 告警静默丢失）
            log.warning(f"P1 tool blacklisted for run: {tool_id} failed {n}x", run=ctx.run_id, tenant=ctx.tenant_id)

    @staticmethod
    def _validate_args(spec: ToolSpec, args: dict) -> None:
        required = (spec.args_schema or {}).get("required", [])
        missing = [k for k in required if k not in args or args[k] in (None, "")]
        if missing:
            raise ToolBadArgs(f"{spec.id} 参数缺失：{missing}（回执含可读缺失清单）")
        props = (spec.args_schema or {}).get("properties", {})
        for k, v in args.items():
            if k not in props:
                raise ToolBadArgs(f"{spec.id} 未知参数 {k}（schema 之外的参数不接受）")
            expected = props[k].get("type")
            if expected == "string" and not isinstance(v, str):
                raise ToolBadArgs(f"{spec.id} 参数 {k} 应为字符串")
            if expected == "integer" and not isinstance(v, int):
                raise ToolBadArgs(f"{spec.id} 参数 {k} 应为整数")

    @staticmethod
    def _spill_large_result(tool_id: str, result: dict) -> dict:
        """>50k 字符落盘给摘要+引用（不截断，TOOLS §8.3）；返回摘要 + file_ref。"""
        dumped = json.dumps(result, ensure_ascii=False, default=str)
        if len(dumped) <= MAX_RESULT_CHARS:
            return result
        settings = get_settings()
        d = os.path.join(settings.large_results_dir, time.strftime("%Y%m%d"))
        os.makedirs(d, exist_ok=True)
        ref = hashlib.sha256(dumped.encode()).hexdigest()[:24]
        path = os.path.join(d, f"{tool_id.replace('.', '_')}_{ref}.json")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(dumped)
        except OSError as exc:  # 落盘失败退化为摘要+错误说明，绝不整包回传撑爆上下文
            log.warning("large result spill failed", tool=tool_id, error=str(exc))
            return {"truncated": True, "summary": dumped[:MAX_RESULT_SUMMARY_CHARS], "spill_error": str(exc)}
        return {
            "truncated": True,
            "summary": dumped[:MAX_RESULT_SUMMARY_CHARS],
            "file_ref": path,
            "chars": len(dumped),
        }


_registry: ToolRegistry | None = None


def get_registry() -> ToolRegistry:
    global _registry
    if _registry is None:
        _registry = ToolRegistry()
    return _registry
