"""AI Plan 服务（I5；ITERATIONS §8 / AI_DESIGN §3.5 / TECH §6 / CONTRACTS GATE-2）。

口径（全部可被用例覆盖——I5 验收句）：
- op 权威清单 = AI_DESIGN §3.5 16 项（TOOLS §7 记 14 项，以 16 为准，TRACEABILITY §9-11）
- 状态机 v1 8 态：pending → accepted|modified|rejected；pending → expired（24h）；
  执行前重判（步骤 3–9）不过 → stale（字段被他人改）或 blocked（权限/止血等）；accepted → executed|execution_failed
- base_field_versions 字段级 stale（〔T21/R29〕）：只有 diff 涉及字段的「值快照」被他人改动才判 stale
  返回 PLAN.STALE_FIELDS；对象其他字段变更不影响（活跃商机天天有跟进，对象级判定会让闸门形同虚设）。
  v1 等价实现（ADR 登记）：业务表无字段级版本号，base_field_versions 存 diff 字段的「值快照」，
  重判时逐字段比对当前值——值未变不 stale，值变即 stale，语义与字段级版本一致。
- Plan 确认人 ≠ 发起人（confirmed_by ≠ creator_id）；单管理员租户 24h 冷却（公示简化版）
- 撤销：窗口 72h（租户可配 24h–7d）；UNDO.EXPIRED / UNDO.CONFLICT；回滚=软删（新建类）
- observe 影子档（G2-1）：判定链全跑、零副作用，只落 ai_observed_action
- GATE-2 机检（G2-1/G2-2）：开 ff_auto_write / 配 autonomy=L1 时校验窗口（≥7 天或 ≥200 次）达成，
  未达成 403 GATE2.NOT_SATISFIED 留痕
- overlay 六键 {disable,max_effect,autonomy,tighten,context_vars,locale}，(tenant,agent,skill) 三键，
  只降不升，双人确认（confirmed_by ≠ proposed_by），单管理员租户 cooling_until=24h
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from ai.contracts import EFFECT_ORDER
from ai.plan_config import AUTO_APPLY_OPS, LOW_RISK_OPS, PILOT_TENANTS, PLAN_OPS
from ai.ledger import AgentRun, AiAgentOverlay, AiObservedAction, AiPlan
from ai.policy.kernel import Decision, Effect, declare_effect
from ai.policy.rbac import has as rbac_has
from ai.tools.registry import ToolCallContext, ToolError, ToolPermDenied, get_registry
from infra.audit_chain import audit_write
from infra.log import get_logger
from infra.snowflake import new_id

log = get_logger("ai.plan")


async def _audit(session: AsyncSession, tenant_id: int, *, action: str, actor_id: int | None,
                 actor_name: str | None = None, target_id: str | None = None,
                 before: dict | None = None, after: dict | None = None) -> None:
    """B-G02 哈希链审计：Plan 生命周期全部写点进 sys_audit_log 哈希链（问题清单 B-P0-3）。

    与业务写同一事务——audit INSERT 失败即整体回滚，链无洞（审计是写路径的一部分，
    不是事后补记）；ai_plan / approval（confirmed_by 落 ai_plan 行）/ ai_observed_action /
    ai_action(auto_applied) / overlay 的每次写都对应一行链上审计。"""
    await audit_write(session, tenant_id, category="ai_plan", action=action,
                      actor_type=2, actor_id=actor_id, actor_name=actor_name,
                      target_type="ai_plan", target_id=str(target_id) if target_id else None,
                      before=before, after=after)

# op 清单/低风险集/AUTO_WRITE 配置移至 ai/plan_config.py（W3.4 拆分）；此处经导入复用。

# L1 自动写的域归属（名册「写由子 Profile 判定」的运行期落点）：op → 子 Profile。
# 首个 L1 试点 = a3_project（任务/跟进域 owner，2026-11-27 升级 AUTO_WRITE + G2 证据见名册注释）；
# 未映射 op 的 auto apply 保持 caller 的 agent_id（M0=READ 继续压死——扩 L1 域必须先走名册升级）
AUTO_APPLY_AGENT: dict[str, str] = {
    # 任务/跟进/录入域 → a3_project（max_effect=AUTO_WRITE，允许 READ/CW/AW）
    "task.create": "a3_project",
    "record.create": "a3_project",
    "record.update": "a3_project",
    "comment.create": "a3_project",
    "task.recordOutcome": "a3_project",
    "mail.draft": "a3_project",
    # 立项/阶段/撞单域 → a2_establish（CONFIRM_WRITE）
    "lead.establish": "a2_establish",
    "stage.advance": "a2_establish",
    "collision.apply": "a2_establish",
    # 投标/赢输单域 → a5_bid（CONFIRM_WRITE）
    "bid_request.submit": "a5_bid",
    "report.submit": "a5_bid",
    # 配置域 → a9_ops（CONFIRM_WRITE）
    "config.write": "a9_ops",
}


def is_pilot_tenant(tenant_id: int | str | None) -> bool:
    """试点租户判定（A-08）：非试点租户的 AUTO_WRITE 全局停用——GATE-2 开闸只作用于名单内。"""
    if not PILOT_TENANTS:
        return False
    return str(tenant_id) in PILOT_TENANTS
# op → 工具映射（B-W02 后 11 映射 + 5 显式 None 留痕——机检 check_contracts 断言）
OP_TOOL = {
    "task.create": "crm.task.create",
    "record.create": "crm.activity.create",
    # crm.opportunity.update 的 op（「补全商机投标要素」）。此前缺这一条：copilot 按工具名反查
    # op 时落到默认的 record.create，确认后用 crm.activity.create 去执行商机更新——必然
    # execution_failed，且报错是误导性的「crm.activity.create 参数缺失」（I6 全量测试实证）
    "record.update": "crm.opportunity.update",
    "comment.create": "crm.activity.create",
    # ── B-W02 新增映射 ──
    "lead.establish": "crm.lead.establish",
    "task.recordOutcome": "task.recordOutcome",
    "approval.submit": "approval.submit",
    "approval.withdraw": "approval.withdraw",
    "collision.apply": "collision.apply",
    "bid_request.submit": "bid_request.submit",
    "config.write": "config.write",   # 租户级 flag 写（平台级键 WITH CHECK 拒，P50 语义不变）
    # ── 显式 None 留痕（非工具类 op；执行分支 fail-closed 标 execution_failed，禁止假执行）──
    "stage.advance": None,      # 系统驱动阶段（ADR-030）：投标受理自动推进，不走工具；crm.opportunity.stage 工具是 copilot 提案面
    "mail.draft": None,         # 起草类：发送一律人工（〔R50〕）；起草本身走话术起草 Skill，不落 Plan 执行
    "suggestion.decide": None,  # 建议采纳裁决 = 人（AI 治理台 P44）；非工具
    "bid_doc.finalize": None,   # 标书定稿审定 = F（global_forbidden bid_doc.approve 域）；finalize 流程随投标域迭代
    "report.submit": None,      # 报告提交以报告域业务状态机为准（report.submit 工具已注册，op 面不接）
}
# 工具 → op（一个工具可对应多个 op：crm.activity.create 兼 record.create / comment.create，取先出现的）
TOOL_OP: dict[str, str] = {}
for _op, _tool in OP_TOOL.items():
    if _tool:
        TOOL_OP.setdefault(_tool, _op)
# 2026-12-05 修复：copilot 目录里的工具必须有自己的 op 归属，不能一律回落到 record.create
# （否则 lead.create/mail.draft/report.submit 的 Plan 会被错误地按 activity.create 执行）。
TOOL_OP.update({
    "crm.lead.create": "record.create",
    "crm.lead.update": "record.update",
    "crm.opportunity.stage": "stage.advance",
    "mail.draft": "mail.draft",
    "report.submit": "report.submit",
})


def plan_tool_id(row: AiPlan) -> str | None:
    """Plan 的实际执行工具：优先 diff.tool_call.tool_id（copilot 单轨），旧行回落 op 映射。

    不能用 OP_TOOL[op] 反推工具：多个工具共享 op（record.create），反查会把 lead.create
    的提案执行成 activity.create；且 mail.draft/report.submit/stage.advance 的 OP_TOOL 为 None。
    """
    diff = row.diff if isinstance(row.diff, dict) else {}
    tool_call = diff.get("tool_call") if isinstance(diff.get("tool_call"), dict) else {}
    return tool_call.get("tool_id") or OP_TOOL.get(row.op)


def _tool_skill_constraints(tool_id: str) -> tuple[Effect, set[str]] | None:
    """按 SKILL.md tools_allow 解析工具的能力上限（M0 编排场景的 SKILL 源）。

    - 工具未被任何技能声明 → None（SKILL 源未启用，沿用平台声明档）
    - 有技能声明 → 取**最严** max_effect + 白名单收窄到该工具本身
      （M0 的 router.classify 是编排技能，tools_allow 为空，不参与工具能力来源；
       若直接执行某技能的 Plan，则走 run 技能自身的 max_effect/tools_allow）。
    """
    from ai.skill_loader import load_skills

    try:
        skills = load_skills()
    except Exception:  # SKILL 目录损坏：不在此处放大为执行失败；其余四源仍生效
        return None
    matches: list[Effect] = []
    for sk in skills.values():
        if tool_id in (sk.tools_allow or []):
            try:
                matches.append(Effect(sk.max_effect))
            except ValueError:
                continue
    if not matches:
        return None
    cap = min(matches, key=lambda e: EFFECT_ORDER[e.value])
    return cap, {tool_id}


async def _plan_overlay(session: AsyncSession, row: AiPlan) -> tuple[dict, str | None]:
    """Plan 执行/确认时的生效 overlay（agent 级 + run 技能级）；返回 (overlay, 技能名)。"""
    skill_name = None
    if row.run_id:
        run_skill = (await session.execute(
            select(AgentRun.skill).where(
                AgentRun.id == row.run_id, AgentRun.tenant_id == row.tenant_id))).first()
        skill_name = run_skill.skill if run_skill else None
    overlay = await effective_overlay(session, row.tenant_id, row.agent_id or "m0_copilot", skill_name)
    return overlay or {}, skill_name


def _check_plan_overlay(row: AiPlan, tool_id: str | None, overlay: dict) -> None:
    """D25 执行期 overlay 收窄：disable / max_effect / tighten.tools.deny 都必须重新生效。"""
    if overlay.get("disable"):
        raise PlanBlocked("租户/Agent overlay 已停用（disable）——Plan 不得执行")
    if not tool_id:
        return
    try:
        spec = get_registry().get(tool_id)
    except ToolError as exc:
        raise PlanBlocked(f"Plan 的执行工具不可用：{exc}") from exc
    cap = overlay.get("max_effect")
    if cap and EFFECT_ORDER[spec.effect.value] > EFFECT_ORDER.get(str(cap), 99):
        raise PlanBlocked(f"overlay max_effect={cap} 低于工具 {tool_id} 的 {spec.effect.value}（OVERLAY_CAP）")
    deny = set(((overlay.get("tighten") or {}).get("tools.deny") or []))
    if tool_id in deny:
        raise PlanBlocked(f"overlay tighten.tools.deny 禁止 {tool_id}（OVERLAY_DENY）")


# 自动执行落库的目标表（撤销软删用）——跟进落 crm_activity、任务落 crm_task
TOOL_UNDO_TABLE = {"crm.task.create": "crm_task", "crm.activity.create": "crm_activity"}
UNDO_WINDOW_DEFAULT_H = 72   # 撤销窗口默认 72h（租户可配 24h–7d）
UNDO_WINDOW_MIN_H = 24
UNDO_WINDOW_MAX_H = 24 * 7
OBSERVE_WINDOW_DAYS = 7      # G2-1：默认 7 天或 ≥200 次触发
OBSERVE_WINDOW_MIN_CALLS = 200
OVERLAY_KEYS = {"disable", "max_effect", "autonomy", "tighten", "context_vars", "locale"}  # 六键白名单
AUTONOMY_LEVELS = ("L0", "observe", "L1")  # L0 提案制 / observe 影子 / L1 自动执行（只降不升）


class PlanError(Exception):
    code = "PLAN.INVALID"

    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.errors = [msg]


class PlanStale(PlanError):
    """字段级 stale：diff 涉及字段的值快照被他人改动（返回 PLAN.STALE_FIELDS + 变化字段）。"""

    code = "PLAN.STALE_FIELDS"

    def __init__(self, changed: list[str]) -> None:
        super().__init__(f"字段已被他人修改，Plan 失效：{changed}（需 AI 重新生成）")
        self.changed = changed


class PlanBlocked(PlanError):
    """执行前重判（步骤 3–9）不通过：止血/权限/数据范围等失效。code=PLAN.BLOCKED（I8 转 blocked 态）。"""

    code = "PLAN.BLOCKED"


class UndoError(PlanError):
    pass


class UndoConflict(UndoError):
    code = "UNDO.CONFLICT"


class UndoExpired(UndoError):
    code = "UNDO.EXPIRED"


class Gate2Error(PlanError):
    """GATE-2 机检不过：未跑满 observe 窗口的档位在配置 L1 / 开 AUTO_WRITE 时被拒并留痕。"""

    code = "GATE2.NOT_SATISFIED"


# ---------------------------------------------------------------- overlay 六键

def validate_overlay(overlay: dict, current: dict | None = None) -> dict:
    """overlay 校验：未知键拒（fail-closed）；只降不升（max_effect 向更弱档、autonomy 向更保守）。"""
    unknown = set(overlay.keys()) - OVERLAY_KEYS
    if unknown:
        raise PlanError(f"overlay 未知键 {sorted(unknown)}（六键白名单：{sorted(OVERLAY_KEYS)}）")
    eff = overlay.get("max_effect")
    if eff is not None and eff not in EFFECT_ORDER:
        raise PlanError(f"max_effect 非法：{eff}（权威枚举 READ/AUTO_WRITE/CONFIRM_WRITE/FORBIDDEN）")
    auto = overlay.get("autonomy")
    if auto is not None and auto not in AUTONOMY_LEVELS:
        raise PlanError(f"autonomy 非法：{auto}（{AUTONOMY_LEVELS}）")
    if current:
        cur_eff, new_eff = current.get("max_effect"), overlay.get("max_effect")
        if cur_eff and new_eff and EFFECT_ORDER[new_eff] > EFFECT_ORDER[cur_eff]:
            raise PlanError(f"max_effect 只降不升：{cur_eff} → {new_eff} 被拒（G2-2）")
        cur_auto, new_auto = current.get("autonomy"), overlay.get("autonomy")
        if cur_auto and new_auto and AUTONOMY_LEVELS.index(new_auto) > AUTONOMY_LEVELS.index(cur_auto):
            raise PlanError(f"autonomy 只降不升：{cur_auto} → {new_auto} 被拒（G2-2）")
    return overlay


async def effective_overlay(session: AsyncSession, tenant_id: int, agent_id: str,
                            skill: str | None = None) -> dict:
    """生效 overlay：agent 级 + skill 级合并（skill 级更细）；仅 state=effective 且冷却已过。"""
    rows = (
        await session.execute(
            select(AiAgentOverlay).where(
                AiAgentOverlay.tenant_id == tenant_id,
                AiAgentOverlay.agent_id == agent_id,
                AiAgentOverlay.state == "effective",
            )
        )
    ).scalars().all()
    agent_level: dict = {}
    skill_level: dict = {}
    for r in rows:
        if r.skill is None:
            agent_level.update(r.overlay or {})  # agent 级打底
        elif skill is not None and r.skill == skill:
            skill_level.update(r.overlay or {})  # skill 级覆盖（更细粒度）
    return {**agent_level, **skill_level}


async def propose_overlay(session: AsyncSession, *, tenant_id: int, proposed_by: int,
                          agent_id: str, skill: str | None, overlay: dict, note: str | None,
                          single_admin: bool) -> dict:
    """发起 overlay 变更（只降不升校验 against 当前 effective）；单管理员租户 cooling_until=24h。"""
    current = await effective_overlay(session, tenant_id, agent_id, skill)
    merged_preview = dict(current)
    merged_preview.update(validate_overlay(overlay, None))
    validate_overlay(overlay, current)  # 相对当前生效值只降不升
    oid = new_id()
    row = AiAgentOverlay(
        id=oid, tenant_id=tenant_id, agent_id=agent_id, skill=skill,
        overlay=validate_overlay(overlay), state="pending_confirm", proposed_by=proposed_by,
        cooling_until=(datetime.now(UTC) + timedelta(hours=24)) if single_admin else None,
        note=(note or "")[:255] or None, gmt_create_time=datetime.now(UTC),
    )
    session.add(row)
    await session.flush()
    return {"overlay_id": str(oid), "state": row.state, "cooling_until": row.cooling_until}


async def confirm_overlay(session: AsyncSession, tenant_id: int, overlay_id: int,
                          confirmer_id: int) -> dict:
    """确认 overlay：confirmed_by ≠ proposed_by（〔R46〕本人不能自审）；单管理员租户须过 24h 冷却。"""
    row = (
        await session.execute(
            select(AiAgentOverlay).where(AiAgentOverlay.id == overlay_id, AiAgentOverlay.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise PlanError("overlay 不存在")
    if row.state != "pending_confirm":
        raise PlanError(f"仅待确认（pending_confirm）可审（当前 {row.state}）")
    if row.proposed_by == confirmer_id:
        # 〔R46〕本人不能自审；仅单管理员租户按「24h 冷却/公示」简化版放行（ITERATIONS §8 验收句）
        if row.cooling_until is None:
            raise PlanError("overlay 确认人 ≠ 发起人（〔R46〕maker-checker）")
        if datetime.now(UTC) < row.cooling_until.replace(tzinfo=UTC):
            raise PlanError("单管理员租户：overlay 变更须过 24h 冷却期（公示简化版）后本人方可确认")
        row.note = ((row.note or "") + "；单管理员冷却后自确认")[:255]
    elif row.cooling_until:
        row.cooling_until = None  # 他人确认即解除冷却
    row.state = "effective"
    row.confirmed_by = confirmer_id
    await session.flush()
    await _audit(session, tenant_id, action="overlay.confirm", actor_id=confirmer_id,
                 target_id=str(row.id),
                 after={"agent_id": row.agent_id, "skill": row.skill, "overlay": row.overlay})
    return {"overlay_id": str(row.id), "state": row.state}


async def reject_overlay(session: AsyncSession, tenant_id: int, overlay_id: int, actor_id: int) -> dict:
    row = (
        await session.execute(
            select(AiAgentOverlay).where(AiAgentOverlay.id == overlay_id, AiAgentOverlay.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if row is None or row.state != "pending_confirm":
        raise PlanError("overlay 不存在或不在待确认态")
    row.state = "rejected"
    row.confirmed_by = actor_id
    await session.flush()
    await _audit(session, row.tenant_id, action="overlay.reject", actor_id=actor_id,
                 target_id=str(row.id), after={"agent_id": row.agent_id, "skill": row.skill})
    return {"overlay_id": str(row.id), "state": row.state}


# ---------------------------------------------------------------- GATE-2 机检（G2-1）

async def observe_window_satisfied(session: AsyncSession, tenant_id: int, agent_id: str,
                                   skill: str | None = None) -> dict:
    """observe 窗口达成判定：≥7 天（首末记录跨度）或 ≥200 次触发；返回可回查明细。"""
    from sqlalchemy import func

    q = (
        select(
            func.count().label("n"),
            func.min(AiObservedAction.gmt_create_time).label("first_at"),
            func.max(AiObservedAction.gmt_create_time).label("last_at"),
        )
        .select_from(AiObservedAction)
        .where(AiObservedAction.tenant_id == tenant_id, AiObservedAction.agent_id == agent_id)
    )
    if skill:
        q = q.where(AiObservedAction.skill == skill)
    row = (await session.execute(q)).mappings().first()
    n = int(row["n"] or 0)
    first_at, last_at = row["first_at"], row["last_at"]
    days = (last_at - first_at).total_seconds() / 86400 if first_at and last_at else 0.0
    return {"count": n, "span_days": round(days, 2),
            "satisfied": n >= OBSERVE_WINDOW_MIN_CALLS or days >= OBSERVE_WINDOW_DAYS,
            "rule": f">={OBSERVE_WINDOW_DAYS}d or >={OBSERVE_WINDOW_MIN_CALLS} calls"}


async def require_gate2_or_raise(session: AsyncSession, tenant_id: int, agent_id: str,
                                 skill: str | None, actor: tuple[int, str]) -> None:
    """开 AUTO_WRITE / 配 autonomy=L1 前的机检：observe 窗口未跑满 → 403 GATE2.NOT_SATISFIED 留痕。"""
    info = await observe_window_satisfied(session, tenant_id, agent_id, skill)
    if not info["satisfied"]:
        # 留痕由调用方（api 组装层）写 SysAuditLog——ai/ 不 import modules（G0-2）
        raise Gate2Error(
            f"GATE-2 未达成：{agent_id}"
            + (f"@{skill}" if skill else "")
            + f" 的 observe 窗口未跑满（{info['rule']}，当前 {info['count']} 次 / {info['span_days']} 天）"
              "——先以 observe 档运行至窗口达成（G2-1）"
        )


# ---------------------------------------------------------------- observe 影子档（G2-1）

async def record_observed(session: AsyncSession, *, tenant_id: int, run_id: int | None,
                          agent_id: str, skill: str | None, skill_version: str | None,
                          op: str, intended_effect: str, effect_decided: str | None,
                          intended_tool: str | None, args: dict | None,
                          denied_reason: str | None, model: str | None, overlay_key: str | None) -> None:
    """判定链全跑后的影子记录（零副作用；GATE-2 机检数据源）。"""
    args_str = json.dumps(args or {}, ensure_ascii=False, sort_keys=True, default=str)
    session.add(AiObservedAction(
        id=new_id(), tenant_id=tenant_id, run_id=run_id, agent_id=agent_id, skill=skill,
        skill_version=skill_version, op=op, intended_effect=intended_effect,
        effect_decided=effect_decided, intended_tool=intended_tool,
        args_digest=hashlib.sha256(args_str.encode()).hexdigest()[:32],
        args_sample={k: (str(v)[:60]) for k, v in (args or {}).items() if not isinstance(v, dict)},
        would_require_plan=op not in AUTO_APPLY_OPS,
        denied_reason=denied_reason, model=model, overlay_key=overlay_key,
    ))
    # GATE-2 机检数据源进哈希链（B-G02）：observe 行可证明未被事后篡改/补录（防「凑窗口」）——
    # 影子记录本身零副作用，但它是 L1 开闸的证据，证据可被静默改写 = GATE-2 失效
    await _audit(session, tenant_id, action="observe.shadow", actor_id=None,
                 after={"op": op, "agent_id": agent_id, "effect_decided": effect_decided,
                        "denied_reason": denied_reason})


async def observe_shadow_enabled(session: AsyncSession, tenant_id: int) -> bool:
    """P1-10 收口：`ff_observe_shadow` 的消费者——observe 影子记录**默认开**（G2-1 的数据源，
    零副作用，不因租户没开开关而断）；显式写入 enabled=false 行（平台级或本租户级）才关。
    注意与 is_flag_on 的「任一层开启即 on」语义相反：关闭是显式动作。
    （原生 SQL 查 sys_feature_flag：ai/ 禁 import modules 的方向禁令，check_architecture G0-2。）"""
    rows = (await session.execute(sql_text(
        "SELECT enabled FROM sys_feature_flag "
        "WHERE flag_key = 'ff_observe_shadow' AND (tenant_id IS NULL OR tenant_id = :t)"),
        {"t": tenant_id})).all()
    for (enabled,) in rows:
        if not enabled:
            return False
    return True


# ---------------------------------------------------------------- Plan 生命周期

def _field_versions_from_target(target: dict | None) -> dict:
    """diff 字段值快照（〔T21〕v1 等价实现，见模块 docstring）。"""
    return dict(target or {})


async def _run_trace_id(session: AsyncSession, run_id: int, tenant_id: int) -> str | None:
    """B-G03 同值贯穿：Plan 事件复用来源 run 的 trace_id（从 agent_runs 行读）。"""
    try:
        row = (await session.execute(
            select(AgentRun.trace_id).where(AgentRun.id == run_id,
                                            AgentRun.tenant_id == tenant_id))).first()
        return row[0] if row and row[0] else None
    except Exception:  # noqa: BLE001
        return None


async def _runlog(session: AsyncSession, tenant_id: int, run_id: int | None) -> object | None:
    """Plan 侧事件流构造（ADR-056）：run_id 缺失（系统派生 Plan）不落事件；失败按 off。"""
    if run_id is None:
        return None
    try:
        from api.routes.flags import is_flag_on
        from ai.runlog.recorder import RunRecorder

        async def _flag_checker(t, key):
            return await is_flag_on(t, key)

        probe = RunRecorder(tenant_id=tenant_id, run_id=int(run_id), trace_id="")
        backend = await probe.resolve_backend_for(tenant_id, flag_reader=_flag_checker)
        if backend == "off":
            return None
        from infra.otel import new_trace_id

        trace_id = await _run_trace_id(session, int(run_id), tenant_id) or new_trace_id()
        return RunRecorder(tenant_id=tenant_id, run_id=int(run_id), trace_id=trace_id,
                           session=session, backend=backend,
                           kill_switch_on=bool(await _flag_checker(tenant_id, "ff_kill_switch")))
    except Exception:  # noqa: BLE001 —— 事件流是叠加不是依赖（shadow 语义本身不驱动行为）
        return None


async def create_plan(session: AsyncSession, *, tenant_id: int, agent_id: str, run_id: int | None,
                      on_behalf: int | None, op: str, target_type: str | None, target_id: str | None,
                      diff: dict, reason: str | None, proposed_by: int, proposed_name: str,
                      current_values: dict | None, skill_version: str | None = None,
                      model: str | None = None, taint: int = 0) -> dict:
    """创建 Plan（pending，expires_at=+24h）。op 必须在 16 项清单内（未知即拒，fail-closed）。"""
    if op not in PLAN_OPS:
        raise PlanError(f"op {op} 不在 AI_DESIGN §3.5 的 16 项清单内（未知即拒）")
    # M9（ADR-057 / 方案 M9）：同对象同 op 的并发提案竞态窗口关闭——事务级 advisory lock
    # 串行化「查旧 pending → supersede」与并发 INSERT，两个 run 同时提案不再出现双 pending。
    if target_type and target_id:
        await session.execute(sql_text(
            "SELECT pg_advisory_xact_lock(hashtext(:k))"),
            {"k": f"plan:{tenant_id}:{target_type}:{target_id}:{op}"})
    # B-W03 superseded：同对象同 op 的旧 pending Plan 被新提案替代（八态的 superseded 赋值路径；
    # 触发场景 = 触发器重评估/用户再次提问——旧提案过期不静默堆积）
    runlog = await _runlog(session, tenant_id, run_id)
    if target_type and target_id:
        olds = (await session.execute(
            select(AiPlan).where(AiPlan.tenant_id == tenant_id, AiPlan.op == op,
                                 AiPlan.target_type == target_type, AiPlan.target_id == str(target_id),
                                 AiPlan.status == "pending", AiPlan.deleted_at.is_(None)))).scalars().all()
        for old_row in olds:
            old_row.status = "superseded"
            old_row.modifier_id, old_row.modifier_name = proposed_by, proposed_name
            if runlog is not None:
                from ai.runlog.events import KIND_PLAN_LIFECYCLE

                await runlog.append(KIND_PLAN_LIFECYCLE, {
                    "plan_id": str(old_row.id), "to": "superseded", "op": old_row.op,
                    "target_type": old_row.target_type, "target_id": old_row.target_id,
                })
    pid = new_id()
    row = AiPlan(
        id=pid, tenant_id=tenant_id, agent_id=agent_id, run_id=run_id, on_behalf=on_behalf,
        op=op, target_type=target_type, target_id=str(target_id) if target_id else None,
        diff=diff, reason=(reason or "")[:1000] or None, status="pending",
        base_field_versions=_field_versions_from_target(current_values),
        taint=taint, skill_version=skill_version, model=model,
        creator_id=proposed_by, creator_name=proposed_name,
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    session.add(row)
    await session.flush()
    await _audit(session, tenant_id, action="plan.create", actor_id=proposed_by,
                 actor_name=proposed_name, target_id=str(pid),
                 after={"op": op, "agent_id": agent_id, "diff": diff})
    if runlog is not None:
        from ai.runlog.events import KIND_PLAN_LIFECYCLE

        await runlog.append(KIND_PLAN_LIFECYCLE, {
            "plan_id": str(pid), "to": "pending", "op": op, "agent_id": agent_id,
            "target_type": target_type, "target_id": str(target_id) if target_id else None,
        })
    return {"plan_id": str(pid), "status": "pending", "expires_at": row.expires_at}


async def _lazy_expire(session: AsyncSession, row: AiPlan) -> bool:
    """惰性过期：pending 且 expires_at 已过 → expired（读时判定，rules 定时作业随 I7）。"""
    if row.status == "pending" and row.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        row.status = "expired"
        await session.flush()
        return True
    return False


async def _recheck_preconditions(session: AsyncSession, row: AiPlan, principal) -> None:
    """Plan 执行前重判原文步骤 3–9（AI_DESIGN §3.4 步骤 2b〔AI17〕）：
    止血/权限/数据范围在执行时重新判定——审批与执行间隔数小时，调岗/移交/撤权必须即时生效。"""
    from ai.gateway import KillSwitchActive, check_kill_switch

    async def _flag_checker(t, key):
        from api.routes.flags import is_flag_on

        return await is_flag_on(t, key)

    try:
        await check_kill_switch(_flag_checker, tenant_id=row.tenant_id)
    except KillSwitchActive as exc:
        raise PlanBlocked("AI 全局止血生效，Plan 暂停执行（KILL.RUNNING）") from exc
    # 功能权限重判（执行主体=确认人）：实际执行工具的 required_permission
    tool_id = plan_tool_id(row)
    if tool_id:
        try:
            spec = get_registry().get(tool_id)
        except ToolError as exc:
            raise PlanBlocked(f"Plan 的执行工具不可用：{exc}") from exc
        if not rbac_has(principal.permissions, spec.required_permission):
            raise PlanBlocked(f"确认人已无 {spec.required_permission} 权限（重判不通过）")
    # D25：租户/Agent overlay 的 disable/max_effect/tools.deny 在执行前重新生效
    overlay, _skill_name = await _plan_overlay(session, row)
    _check_plan_overlay(row, tool_id, overlay)
    # 写档 Effect 重判（global_forbidden 不可越）：用实际工具名，避免 op 别名绕过红线
    decision: Decision = declare_effect(tool_id or f"plan.{row.op}", Effect.CONFIRM_WRITE)
    if decision.effect is Effect.FORBIDDEN:
        raise PlanBlocked(f"工具/op {tool_id or row.op} 已列入 global_forbidden（重判不通过）")


async def _check_field_stale(session: AsyncSession, row: AiPlan) -> None:
    """字段级 stale 重判（〔R29〕）：diff 涉及字段当前值 ≠ base_field_versions 快照 → PLAN.STALE_FIELDS。"""
    if not row.base_field_versions or not row.target_id:
        return
    # target_type 有两种来源：copilot._target_of 给表名（crm_opportunity），兜底分支给对象名
    # （opportunity）——此前只认对象名，而 copilot 落库的恒为表名，判定从未被进入（I6 全量测试实证）
    kind = (row.target_type or "").removeprefix("crm_")
    table_map = {"opportunity": "crm_opportunity", "lead": "crm_lead", "customer": "crm_customer"}
    if kind not in table_map:
        return
    cols = list(row.base_field_versions.keys())
    if not cols:
        return
    if any(not c.replace("_", "").isalnum() for c in cols):
        raise PlanError("base_field_versions 含非法字段名")
    sql = sql_text(
        f"SELECT {', '.join(cols)} FROM {table_map[kind]} "
        "WHERE id = :id AND tenant_id = :t AND deleted_at IS NULL"
    )
    current = (await session.execute(sql, {"id": int(row.target_id), "t": row.tenant_id})).mappings().first()
    if current is None:
        raise PlanBlocked("目标对象已删除（重判不通过）")
    changed = [c for c in cols if str(current[c]) != str(row.base_field_versions[c])]
    if changed:
        raise PlanStale(changed)


async def accept_plan(session: AsyncSession, row: AiPlan, confirmer_id: int, confirmer_name: str,
                      principal, single_admin: bool, *, modified_diff: dict | None = None) -> dict:
    """确认 Plan（pending → accepted|modified → 立即执行 → executed/execution_failed）。

    - confirmed_by ≠ proposed_by（maker-checker）；单管理员租户走 24h 冷却（可自确认但须过冷却）
    - 执行前重判 3–9：不过 → stale（字段级）或 blocked；均不静默执行
    - B-W03 modified：确认人修改 args（modified_diff ≠ 原始 args）→ status=modified，
      diff 记「AI 提案 vs 人改后」两版（八态 modified 赋值路径；执行以人改后为准）
    """
    await _lazy_expire(session, row)  # 协程未 await = 从未执行：过期 Plan 仍可被接受
    if row.status != "pending":
        raise PlanError(f"仅待确认（pending）Plan 可接受（当前 {row.status}）")
    if modified_diff is not None:
        original = (row.diff or {}).get("args") or {}
        if modified_diff != original:
            row.diff = {"args": modified_diff, "original_args": original,
                        "modified_by": confirmer_id}
            row.status = "modified"
            row.confirmed_by = confirmer_id
            await session.flush()
            await _audit(session, row.tenant_id, action="plan.modified", actor_id=confirmer_id,
                         target_id=str(row.id), before={"status": "pending"},
                         after={"status": "modified", "diff": row.diff})
            return {"plan_id": str(row.id), "status": "modified"}
    # maker-checker 分级（2026-11-28 裁决，REVIEW_FINDINGS「AI 产物确认人 ≠ 发起人」的适用面澄清）：
    #   - 高风险 op（立项/阶段/金额/对外/治理配置）维持双签——三员分立的内控本意；
    #   - 低风险弱值写（v2.2 §5.10 的 L1 候选：任务/跟进/评论）允许委托人本人确认——
    #     「用户在 AI 助手一句话委托 → AI 结构化成 Plan → 本人卡片验收」是 PRD §5.7.8
    #     对话委托 + 卡片验收的**设计形态**；一刀切双签会让 AI 助手全部写操作需要第二人在场，
    #     功能不可用（实测：本人建任务被 maker-checker 拦死）。AI 主动派生的 Plan（creator=系统）
    #     本就不受此拦截——原实现实际只拦住了唯一正当的对话委托场景。
    if row.creator_id == confirmer_id and row.op not in LOW_RISK_OPS:
        if not single_admin:
            raise PlanError("Plan 确认人 ≠ 发起人（maker-checker，ITERATIONS §8 验收；"
                            "任务/跟进/评论类低风险写除外——对话委托由委托人本人验收）")
        cooled = row.gmt_create_time.replace(tzinfo=UTC) + timedelta(hours=24)
        if datetime.now(UTC) < cooled:
            raise PlanError("单管理员租户：Plan 须过 24h 冷却期（公示简化版）后本人方可确认")
        row.reason = ((row.reason or "") + "；单管理员冷却后自确认")[:1000]
    # 执行前重判 3–9（B-W03 收口，2026-11-28 核查修复）：不过必须**持久化** stale/blocked 后再抛——
    # 此前只抛异常不落库，行状态永挂 pending（八态机 stale/blocked 从未可达）
    try:
        await _recheck_preconditions(session, row, principal)
        await _check_field_stale(session, row)
    except PlanStale as exc:
        row.status = "stale"
        row.reason = ((row.reason or "") + f"；stale：{exc}")[:1000]
        await session.flush()
        _rl = await _runlog(session, row.tenant_id, row.run_id)
        if _rl is not None:
            from ai.runlog.events import KIND_PLAN_LIFECYCLE

            await _rl.append(KIND_PLAN_LIFECYCLE, {"plan_id": str(row.id), "to": "stale",
                                                   "op": row.op, "reason": str(exc)[:200]})
        raise
    except PlanBlocked as exc:
        row.status = "blocked"
        row.reason = ((row.reason or "") + f"；blocked：{exc}")[:1000]
        await session.flush()
        _rl = await _runlog(session, row.tenant_id, row.run_id)
        if _rl is not None:
            from ai.runlog.events import KIND_PLAN_LIFECYCLE

            await _rl.append(KIND_PLAN_LIFECYCLE, {"plan_id": str(row.id), "to": "blocked",
                                                   "op": row.op, "reason": str(exc)[:200]})
        raise
    row.status = "accepted"
    row.confirmed_by = confirmer_id
    await session.flush()
    await _audit(session, row.tenant_id, action="plan.accept", actor_id=confirmer_id,
                 actor_name=confirmer_name, target_id=str(row.id),
                 before={"status": "pending"}, after={"status": "accepted", "op": row.op})
    # M4（ADR-057）：Plan 批准 = 挂起 run 的「喂值恢复」——落 RUN_RESUMED 事实后再执行。
    # 重判（_recheck_preconditions/_check_field_stale）已在上方作为恢复期校验跑过，语义同构。
    _rl = await _runlog(session, row.tenant_id, row.run_id)
    if _rl is not None:
        from ai.runlog.events import KIND_PLAN_LIFECYCLE, KIND_RUN_RESUMED

        await _rl.append(KIND_RUN_RESUMED, {
            "resumed_by": str(confirmer_id), "plan_id": str(row.id), "op": row.op,
            "value_digest": hashlib.sha256(json.dumps(row.diff or {}, ensure_ascii=False,
                                                      sort_keys=True, default=str).encode()).hexdigest()[:16],
        })
        await _rl.append(KIND_PLAN_LIFECYCLE, {"plan_id": str(row.id), "to": "accepted", "op": row.op})
    return {"plan_id": str(row.id), "status": "accepted"}


async def reject_plan(session: AsyncSession, row: AiPlan, actor_id: int, actor_name: str,
                      note: str | None) -> dict:
    if row.status != "pending":
        raise PlanError(f"仅待确认（pending）Plan 可拒绝（当前 {row.status}）")
    row.status = "rejected"
    row.confirmed_by = actor_id
    row.error = (note or "")[:400] or None
    row.modifier_id, row.modifier_name = actor_id, actor_name
    await session.flush()
    await _audit(session, row.tenant_id, action="plan.reject", actor_id=actor_id,
                 actor_name=actor_name, target_id=str(row.id),
                 before={"status": "pending"}, after={"status": "rejected", "note": row.error})
    _rl = await _runlog(session, row.tenant_id, row.run_id)
    if _rl is not None:
        from ai.runlog.events import KIND_PLAN_LIFECYCLE

        await _rl.append(KIND_PLAN_LIFECYCLE, {"plan_id": str(row.id), "to": "rejected",
                                               "op": row.op, "note": (note or "")[:200]})
    return {"plan_id": str(row.id), "status": "rejected"}


def _lazy_expire_scan(session: AsyncSession) -> None:
    """批量惰性过期由查询侧调用（同事务内 flush）。"""


async def execute_plan(session: AsyncSession, row: AiPlan, principal) -> dict:
    """accepted → 执行（Gateway 完整链：registry.call 确定性执行）→ executed/execution_failed。

    execution_failed 通知 on_behalf 与创建人（WS/通知随批次补）；重试走新 Plan，不复活本条〔AI51〕。
    """
    # 实际执行工具从 diff.tool_call 解析（不能用 OP_TOOL 反推：record.create 对应多个工具）
    tool_id = plan_tool_id(row)
    # ADR-056：执行期事件（TOOL_CALLED/TOOL_RESULT）——工具面从「事后 JSON 摘要」变为过程事实
    runlog = await _runlog(session, row.tenant_id, row.run_id)
    _tool_span = None  # M6：非 LLM 步骤 span（B-G03 观测面延伸：run → 工具执行父子树）
    if runlog is not None:
        from ai.runlog.events import KIND_PLAN_LIFECYCLE, KIND_TOOL_CALLED, args_digest

        await runlog.append(KIND_PLAN_LIFECYCLE, {"plan_id": str(row.id), "to": "executing", "op": row.op})
        await runlog.append(KIND_TOOL_CALLED, {"tool_id": tool_id, "op": row.op,
                                               "args_digest": args_digest(row.diff or {})})
        try:
            from infra.otel import new_trace_id, start_detached_span

            _tool_span = start_detached_span(f"nova.agent.tool {tool_id}",
                                             runlog.trace_id or new_trace_id(),
                                             {"nova.op": row.op, "plan_id": str(row.id),
                                              "run_id": str(row.run_id)})
        except Exception:  # noqa: BLE001 —— 观测是叠加不是依赖
            _tool_span = None
    # agent cap 不注入：Plan 执行主体 = 确认人（accept 的 maker-checker 已把关）；
    # 「Agent 能力」源约束的是 Agent 的自动写（maybe_auto_apply / 触发器），非人工确认执行
    ctx = ToolCallContext(
        run_id=row.run_id or new_id(), tenant_id=row.tenant_id,
        user_id=principal.user_id, permissions=principal.permissions,
        caller_tokens=list(principal.caller_tokens), data_scope=principal.data_scope,
        realname=principal.realname, on_behalf=row.on_behalf, plan_id=row.id,
        taint=int(row.taint or 0),
    )
    # D25：overlay 在确认/执行两处都必须重新生效（disable/max_effect/tools.deny）
    try:
        overlay, _skill_name = await _plan_overlay(session, row)
        ctx.overlay_max = overlay.get("max_effect")
        ctx.overlay_deny_tools = set((overlay.get("tighten") or {}).get("tools.deny") or [])
        _check_plan_overlay(row, tool_id, overlay)
    except PlanBlocked as exc:
        row.status = "blocked"
        row.error = str(exc)[:400]
        await session.flush()
        await _audit(session, row.tenant_id, action="plan.blocked",
                     actor_id=principal.user_id, actor_name=principal.realname,
                     target_id=str(row.id), after={"op": row.op, "tool_id": tool_id, "error": row.error})
        raise
    # SKILL 源：Plan 所属 run 的 skill 上限 + tools_allow（人工确认不豁免技能声明——
    # 否则「技能只读」的提案被确认后仍可执行越权写工具）。
    # M0 编排技能（router.classify）tools_allow 为空：回落到「声明该工具的子技能」上限，
    # 否则 M0 的 READ 上限会把所有已确认写 Plan 压成 SKILL_CAP（2026-12-05 修复）。
    try:
        if row.run_id:
            from ai.skill_registry import resolve_skill

            _run_skill = (await session.execute(
                select(AgentRun.skill, AgentRun.skill_version).where(
                    AgentRun.id == row.run_id, AgentRun.tenant_id == row.tenant_id))).first()
            if _run_skill and _run_skill.skill:
                _resolved = await resolve_skill(session, row.tenant_id, _run_skill.skill,
                                                version=_run_skill.skill_version,
                                                agent_id=None)
                run_tools = set(_resolved.tools_allow or [])
                if run_tools:
                    if tool_id and tool_id not in run_tools:
                        raise PlanBlocked(f"skill {_run_skill.skill} 未声明工具 {tool_id}（SKILL.TOOL_NOT_ALLOWED）")
                    ctx.skill_max_effect = Effect(_resolved.max_effect)
                    ctx.skill_tools_allow = run_tools
                elif tool_id:
                    constraints = _tool_skill_constraints(tool_id)
                    if constraints:
                        ctx.skill_max_effect, ctx.skill_tools_allow = constraints
    except PlanBlocked as exc:
        row.status = "blocked"
        row.error = str(exc)[:400]
        await session.flush()
        await _audit(session, row.tenant_id, action="plan.blocked",
                     actor_id=principal.user_id, actor_name=principal.realname,
                     target_id=str(row.id), after={"op": row.op, "tool_id": tool_id, "error": row.error})
        raise
    except Exception as exc:  # noqa: BLE001 — skill 加载失败不阻断已确认 Plan；tool 声明档仍是硬顶
        from ai.skill_registry import SkillNotAvailable

        if isinstance(exc, SkillNotAvailable):
            # W3：技能已隔离/被租户关闭/无 active 版本——已确认 Plan 也不得绕过生命周期
            raise
        log.warning("plan skill cap load failed", plan=str(row.id), error=str(exc))
    if tool_id is None:
        # op 无工具映射且旧行未带 diff.tool_call（如 stage.advance 的系统驱动路径）——
        # fail-closed 标 execution_failed，绝不假标 executed（「AI 只提案 + 确定性代码执行」红线）
        row.status = "execution_failed"
        row.error = f"op={row.op} 的确定性执行器未接入（占位分支禁止假执行）"
        row.executed_at = datetime.now(UTC)
        row.modifier_id, row.modifier_name = principal.user_id, principal.realname
        await session.flush()
        await _audit(session, row.tenant_id, action="plan.execution_failed",
                     actor_id=principal.user_id, actor_name=principal.realname,
                     target_id=str(row.id), after={"op": row.op, "error": row.error})
        return {"plan_id": str(row.id), "status": "execution_failed", "error": row.error}
    diff = row.diff if isinstance(row.diff, dict) else {}
    args = dict(diff.get("args") if "args" in diff else (diff.get("tool_call") or {}).get("args") or {})
    try:
        _tool_spec = get_registry().get(tool_id)
        # 人确认执行：AUTO_WRITE 工具按 CONFIRM_WRITE 请求（只走人确认路径，不再自动写）
        _requested = Effect.CONFIRM_WRITE if _tool_spec.effect is Effect.AUTO_WRITE else _tool_spec.effect
        result = await get_registry().call(ctx, tool_id, args, requested_effect=_requested)
    except ToolPermDenied as exc:
        row.status = "execution_failed"
        row.error = str(exc)[:400]
        await session.flush()
        await _audit(session, row.tenant_id, action="plan.execution_failed",
                     actor_id=principal.user_id, actor_name=principal.realname,
                     target_id=str(row.id), after={"op": row.op, "error": row.error})
        raise PlanBlocked(str(exc)) from exc
    except ToolError as exc:
        row.status = "execution_failed"
        row.error = str(exc)[:400]
        await session.flush()
        await _audit(session, row.tenant_id, action="plan.execution_failed",
                     actor_id=principal.user_id, actor_name=principal.realname,
                     target_id=str(row.id), after={"op": row.op, "error": row.error})
        if runlog is not None:
            from ai.runlog.events import KIND_PLAN_LIFECYCLE, KIND_TOOL_RESULT

            await runlog.append(KIND_TOOL_RESULT, {"tool_id": tool_id, "ok": False,
                                                   "error": str(exc)[:200]})
            await runlog.append(KIND_PLAN_LIFECYCLE, {"plan_id": str(row.id),
                                                      "to": "execution_failed", "op": row.op})
        if _tool_span is not None:
            from infra.otel import mark_span_error

            mark_span_error(_tool_span, exc)
            _tool_span.end()
        # 〔AI51〕重试语义：Plan 不复活——失败事实留痕后由新 Plan 承接（STATE_DELTA 提示重试上限）
        return {"plan_id": str(row.id), "status": "execution_failed", "error": str(exc)}
    row.status = "executed"
    row.executed_at = datetime.now(UTC)
    row.undo_payload = result.get("_undo") or None
    row.modifier_id, row.modifier_name = principal.user_id, principal.realname
    await session.flush()
    await _audit(session, row.tenant_id, action="plan.executed", actor_id=principal.user_id,
                 actor_name=principal.realname, target_id=str(row.id),
                 after={"op": row.op, "tool_id": tool_id,
                        "result_keys": sorted(k for k in result.keys() if not k.startswith("_"))})
    if runlog is not None:
        from ai.runlog.events import KIND_PLAN_LIFECYCLE, KIND_TOOL_RESULT

        await runlog.append(KIND_TOOL_RESULT, {"tool_id": tool_id, "ok": True,
                                               "result_digest": sorted(k for k in result.keys() if not k.startswith("_"))})
        await runlog.append(KIND_PLAN_LIFECYCLE, {"plan_id": str(row.id), "to": "executed", "op": row.op})
    if _tool_span is not None:
        _tool_span.end()
    return {"plan_id": str(row.id), "status": "executed", "result": result}


# ---------------------------------------------------------------- auto_applied + 撤销（G2-3/G2-4）

def undo_window_hours(tenant_undo_h: int | None) -> int:
    """撤销窗口：默认 72h，租户可配 24h–7d（越界回落默认）。"""
    if tenant_undo_h is None:
        return UNDO_WINDOW_DEFAULT_H
    return max(UNDO_WINDOW_MIN_H, min(UNDO_WINDOW_MAX_H, int(tenant_undo_h)))


async def maybe_auto_apply(session: AsyncSession, *, tenant_id: int, run_id: int | None,
                           agent_id: str, on_behalf: int | None, op: str, args: dict,
                           proposed_by: int, proposed_name: str, ff_auto_write: bool,
                           overlay: dict, ctx: "ToolCallContext", undo_window_h: int | None = None,
                           tool_id: str | None = None) -> dict | None:
    """auto_applied 分支（G2-4）：op ∈ 低风险白名单 ∧ ToolSpec=AUTO_WRITE ∧ ff_auto_write
    ∧ overlay 未禁用 ∧ autonomy=L1。

    命中：直接确定性执行（registry.call(require_auto_write=True)），ai_action 记 auto_applied
    + undo_payload + undo_deadline。未命中返回 None（调用方回落产 Plan 提案）。

    2026-12-05 修复（GATE-2 绕过）：此前只看 op 白名单，record.create/comment.create 的
    ToolSpec 仍是 CONFIRM_WRITE，会被直接执行——人确认闸被跳过；且 lead.create 与
    activity.create 共享 record.create，反查 OP_TOOL 会执行错工具。现在必须：
    ① 提案工具与 op 的官方映射一致；② 工具声明档确为 AUTO_WRITE；③ call 层再校验定级未被
    taint/overlay/skill 压档（require_auto_write）。
    """
    if not ff_auto_write or op not in AUTO_APPLY_OPS:
        return None
    if not is_pilot_tenant(tenant_id):
        # A-08 验收「非试点租户 L1 开启 = 0」：白名单租户外一律回落 Plan 提案
        return None
    if overlay.get("disable"):
        return None
    if overlay.get("autonomy") not in (None, "L1"):
        return None
    expected_tool = OP_TOOL.get(op)
    actual_tool = tool_id or expected_tool
    if actual_tool is None or actual_tool != expected_tool:
        return None
    try:
        spec = get_registry().get(actual_tool)
    except ToolError:
        return None
    if spec.effect is not Effect.AUTO_WRITE:
        # L1 候选面里仍有 CW 工具（record.create/comment.create/task.recordOutcome）——
        # 未升级 ToolSpec 前一律人确认，绝不因 op 在白名单就执行
        return None
    # Agent 能力源（B-W01 权威四源）在此生效：auto_apply = **子 Profile** 的自动写——
    # agents.yaml「M0 不持写工具（READ），写由子 Profile 的 skill 判定」：判定链主体按
    # op 域归属映射到子 Profile（首个 L1 试点 = a3_project，2026-11-27 升级 + G2 证据见名册注释），
    # 未映射的 op 保持 caller 的 agent_id（READ 名册继续压死——新增 L1 域必须走名册升级，不给代码留旁路）
    ctx.agent_id = AUTO_APPLY_AGENT.get(op, agent_id)
    try:
        result = await get_registry().call(ctx, actual_tool, args, require_auto_write=True)
    except ToolError:
        return None  # 自动执行失败静默回落为 Plan 提案（人确认路径兜底）
    from ai.ledger import AiAction

    aid = new_id()
    session.add(AiAction(
        id=aid, tenant_id=tenant_id, run_id=run_id, kind="copilot",
        target_type=actual_tool.split(".")[1],
        diff={"tool_call": {"tool_id": actual_tool, "args": args}},
        evidence={"auto_applied": True, "op": op, "overlay": overlay},
        status="auto_applied", proposed_by=proposed_by,
            undo_payload={"op": op, "tool_id": actual_tool,
                      # 目标表 + 落库时的乐观锁版本：撤销按「仍是他落下时的那一版」条件回滚，
                      # 后续有人改过即 UNDO.CONFLICT（TECH〔T18〕步骤 2）
                      "table": TOOL_UNDO_TABLE.get(actual_tool),
                      "result": {k: str(v) for k, v in result.items() if k in ("task_id", "activity_id", "version")}},
        creator_id=proposed_by, creator_name=proposed_name,
    ))
    # undo_deadline 落 executed_at 语义位之外另存 undo_payload（v1：窗口起算=写入时刻）
    deadline = datetime.now(UTC) + timedelta(hours=undo_window_hours(undo_window_h))
    await session.flush()
    await _audit(session, tenant_id, action="action.auto_applied", actor_id=proposed_by,
                 actor_name=proposed_name, target_id=str(aid),
                 after={"op": op, "tool_id": tool_id, "undo_deadline": deadline.isoformat()})
    return {"action_id": str(aid), "status": "auto_applied", "tool_id": tool_id, "result": result,
            "undo_deadline": deadline.isoformat()}


async def undo_action(session: AsyncSession, tenant_id: int, action_id: int, actor: tuple[int, str],
                      undo_window_h: int | None = None, rollback=None) -> dict:
    """撤销自动执行（5 步〔T18〕）：窗口校验 → 冲突校验 → 回滚（rollback 回调注入）→ undone。

    rollback(target_id) -> None 由 api 组装层注入（ai/ 不写业务表——回滚走 modules 同源实现）；
    未传 rollback 时仅校验并标记 undone（dry-run 语义）。"""
    from ai.ledger import AiAction

    row = (
        await session.execute(
            select(AiAction).where(AiAction.id == action_id, AiAction.tenant_id == tenant_id,
                                   AiAction.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if row is None or row.status != "auto_applied":
        raise PlanError("仅 auto_applied 卡片可撤销")
    undo = row.undo_payload or {}
    # 1. 窗口校验（undo 起算=创建时刻）
    created = row.gmt_create_time.replace(tzinfo=UTC)
    if datetime.now(UTC) > created + timedelta(hours=undo_window_hours(undo_window_h)):
        raise UndoExpired(f"撤销窗口已过（{undo_window_hours(undo_window_h)}h）——UNDO.EXPIRED")
    # 2/3. 冲突校验 + 回滚：目标由 rollback 实现校验（不存在/已变更 → UNDO.CONFLICT）
    target_id = undo.get("result", {}).get("task_id") or undo.get("result", {}).get("activity_id")
    if not target_id:
        raise UndoConflict("undo_payload 缺目标 id——UNDO.CONFLICT")
    if rollback is not None:
        await rollback(int(target_id))
    # 4. undone + 5. 审计进哈希链（B-G02：撤销也是写，链上可查「谁在窗口内撤了什么」）
    row.status = "undone"
    row.modifier_id, row.modifier_name = actor
    await session.flush()
    await _audit(session, tenant_id, action="action.undone", actor_id=actor[0],
                 actor_name=actor[1], target_id=str(row.id),
                 before={"status": "auto_applied"}, after={"undone_target": str(target_id)})
    return {"action_id": str(row.id), "status": "undone", "undone_target": str(target_id)}
