"""报告生成装配层（AI_INSIGHT_GOVERNANCE_DESIGN §4.1/§4.2）。

职责：把 modules/report 的确定性能力与 ai/ 的技能/模型调用装配起来。
边界：本文件属于 api/ 组装层，允许 import modules 与 ai；modules/report 自身不 import ai。
"""
from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.gateway import KillSwitchActive, check_kill_switch
from ai.ledger import AgentRun
from ai.skill_registry import try_resolve_skill
from infra.context_assembler import CacError, CacItem, assemble
from infra.llm_gateway import LlmUnavailable
from infra.llm_json import parse_json_object
from infra.log import get_logger
from infra.model_call import call_model
from infra.snowflake import new_id
from modules.identity.service import is_flag_on, is_flag_value
from modules.report import facts as fact_service
from modules.report import renderer, service as report_service
from modules.report.models import AiFactBundle

AGENT_ID = "a7_analyst"
SKILL_ID = "report.weekly"
REPORT_CAC_BUDGET_TOKENS = 24000
log = get_logger("report.assembly")
DEFAULT_SYSTEM = (
    "你是 NovaCRM 经营分析师。只输出 JSON："
    '{"conclusion":"≤150字总结","claims":[{"text":"结论","evidence_key":"事实包字段名"}],'
    '"risks":[{"text":"风险","evidence_key":"事实包字段名"}],"next_step":"下周关注"}。'
    "数字只能照录事实包；缺失就说明缺失，不得编造；不要输出表格。"
)
# 过渡契约：report.weekly v1 已 active 且正文哈希钉扎（改正文会触发 BODY_DRIFT），
# 新报告制品先用「v1 rubric + 追加输出 schema」运行；v2 走完整 Skill 生命周期后再替换。
ARTIFACT_SCHEMA = (
    "【报告制品输出补充，优先于上文示例字段】必须输出 JSON："
    '{"conclusion":"≤150字","claims":[{"text":"...","evidence_key":"..."}],'
    '"risks":[{"text":"...","evidence_key":"..."}],"next_step":"..."}。'
    "claims/risks 的 evidence_key 必须来自事实包 evidence_index；不要输出表格；"
    "缺失数据必须明说，不得编造。"
)


async def _kill_switch_active(tenant_id: int) -> bool:
    async def _flag_checker(tid, key):
        return await is_flag_on(tid, key)
    try:
        await check_kill_switch(_flag_checker, tenant_id=tenant_id)
        return False
    except KillSwitchActive:
        return True


async def _cac_mode(tenant_id: int) -> str:
    """CC4：`ff_cac_assembler` 三态（读取失败按 off）。"""
    try:
        raw = await is_flag_value(tenant_id, "ff_cac_assembler")
    except Exception:  # noqa: BLE001
        return "off"
    if raw is True:
        return "on"
    text = str(raw).strip().lower() if raw is not None else ""
    return text if text in ("on", "shadow", "off") else "off"


def build_report_prompt(skill_body: str | None, facts: str,
                        data_class: int | None) -> tuple[str, str]:
    """CC4 纯函数：报告 rubric 进 Z1、事实包进 Z4；返回 (system, user)。"""
    system = f"{skill_body}\n\n{ARTIFACT_SCHEMA}" if skill_body else DEFAULT_SYSTEM
    system = assemble(
        [CacItem("Z1", f"skill.{SKILL_ID}", system, provenance="platform", data_class=1),
         CacItem("Z4", "report.factpack", facts, provenance="platform",
                 data_class=max(1, int(data_class or 2)))],
        skill_id=SKILL_ID, budget_tokens=REPORT_CAC_BUDGET_TOKENS).system
    return system, "按 rubric 输出报告 JSON；claims/risks 的 evidence_key 必须来自事实包 evidence_index。"


async def _narrative(session: AsyncSession, tenant_id: int, payload: dict,
                     skill_body: str | None, skill_version: str,
                     data_class: int | None) -> tuple[dict | None, str, str | None, dict]:
    """调用报告技能；失败返回 None（由调用方走确定性 fallback）。"""
    facts = ("事实包（系统确定性聚合；数字以此为准）：\n"
             f"{json.dumps(payload, ensure_ascii=False, default=str)}\n\n"
             "按 rubric 输出 JSON；claims/risks 的 evidence_key 必须来自事实包 evidence_index。")
    user = facts
    try:
        system = f"{skill_body}\n\n{ARTIFACT_SCHEMA}" if skill_body else DEFAULT_SYSTEM
        # CC4：on 时事实包进 Z4、rubric 进 Z1；装配失败回退 legacy（报告可用性优先）
        if await _cac_mode(tenant_id) == "on":
            try:
                system, user = build_report_prompt(skill_body, facts, data_class)
            except CacError:
                pass
        result = await call_model(
            tenant_id=tenant_id, route_key="*.evaluate", agent_id=AGENT_ID,
            skill_version=skill_version, call_data_class=data_class,
            system=system, user_content=user,
            response_json=True, max_tokens=1200, temperature=0.3,
        )
        parsed = parse_json_object(result.content)
        if parsed is None:
            return None, result.model, "LLM_INVALID_JSON", {
                "model": result.model, "tokens_in": result.tokens_in, "tokens_out": result.tokens_out}
        return parsed, result.model, None, {
            "model": result.model, "tokens_in": result.tokens_in, "tokens_out": result.tokens_out}
    except LlmUnavailable:
        return None, "unavailable", "LLM_UNAVAILABLE", {}
    except Exception as exc:  # noqa: BLE001 —— 模型失败必须降级为规则报告，不能 500
        return None, "error", f"LLM_ERROR:{type(exc).__name__}"[:64], {}


async def generate_weekly_report(session: AsyncSession, tenant_id: int, actor: tuple[int, str], *,
                                 period: str | None = None, refresh: bool = True,
                                 fact_bundle_id: int | None = None) -> dict:
    """生成/重生成周报制品；返回 report/revision/batch 信息（不 commit）。"""
    uid, uname = actor
    if await _kill_switch_active(tenant_id):
        raise RuntimeError("KILL.RUNNING")
    bundle = None
    if fact_bundle_id is not None:
        bundle = (await session.execute(
            select(AiFactBundle).where(
                AiFactBundle.id == fact_bundle_id, AiFactBundle.tenant_id == tenant_id,
                AiFactBundle.deleted_at.is_(None)))).scalars().first()
        if bundle is None:
            raise ValueError("FACT_BUNDLE.NOT_FOUND")
        payload = bundle.payload
        payload_sha = bundle.payload_sha
        dq = bundle.data_quality
        bundle_as_of = bundle.as_of
        start, end = bundle.period_start, bundle.period_end
    else:
        built = await fact_service.build_weekly_factpack(session, tenant_id=tenant_id, period=period)
        payload, payload_sha, dq = built["payload"], built["payload_sha"], built["data_quality"]
        bundle_as_of = datetime.now(UTC)
        start, end = fact_service.resolve_period(period)
    if start is None or end is None:
        raise ValueError("REPORT.PERIOD_INVALID")

    spec = await try_resolve_skill(session, tenant_id, SKILL_ID, agent_id=AGENT_ID)
    skill_body = spec.body if spec else None
    skill_version = spec.version if spec else "unknown"
    skill_data_class = spec.max_data_class if spec else None
    narrative, model, llm_error, usage = await _narrative(
        session, tenant_id, payload, skill_body, skill_version, skill_data_class)
    generated_by = "llm"
    if narrative is None:
        narrative = renderer.fallback_narrative(payload)
        generated_by = "rule_fallback"
    content_md, content_json = renderer.render_report(
        payload, narrative, generated_by=generated_by, degraded_reason=llm_error)
    if not refresh and bundle is not None:
        # 复用事实包重生成叙事：仍会写新 revision，不覆盖历史
        pass
    if bundle is None:
        bundle = await report_service.create_fact_bundle(
            session, tenant_id, kind="weekly_report", payload=payload, payload_sha=payload_sha,
            data_quality=dq, as_of=bundle_as_of, period_start=start, period_end=end,
            actor=actor)
    report = await report_service.get_or_create_report(
        session, tenant_id, kind="weekly_report", period_start=start, period_end=end,
        title=f"经营周报 {start.isoformat()} ~ {end.isoformat()}", actor=actor)
    revision = await report_service.add_revision(
        session, tenant_id, report, content_md=content_md, content_json=content_json,
        content_sha=renderer.content_sha(content_md), fact_bundle=bundle,
        generated_by=generated_by, skill_id=SKILL_ID, skill_version=skill_version, model=model,
        degraded=bool(content_json.get("degraded")), degraded_reason=content_json.get("degraded_reason"),
        run_id=None, actor=actor)
    batch = await report_service.create_report_review_batch(
        session, tenant_id, report, revision, actor=actor)
    run = AgentRun(
        id=new_id(), tenant_id=tenant_id, agent_id=AGENT_ID, skill=SKILL_ID,
        skill_version=skill_version, trigger="scheduled", queue_class="batch", status=1, turns=1,
        tokens_in=usage.get("tokens_in"), tokens_out=usage.get("tokens_out"),
        model=usage.get("model"), degraded=generated_by != "llm",
        error=None if generated_by == "llm" else llm_error,
        creator_id=uid, creator_name=uname,
    )
    session.add(run)
    await session.flush()
    revision.run_id = run.id
    # CC20：报告草稿落 run 级工作区（发布前只在此草稿区；发布时由发布路由提升）
    workspace: dict | None = None
    if await is_flag_on(tenant_id, "ff_draft_workspace"):
        try:
            from infra.workspace import put_draft, report_draft_name

            workspace = await put_draft(
                tenant_id=tenant_id, run_id=int(run.id),
                name=report_draft_name(report.id, revision.revision_no),
                content=content_md.encode("utf-8"))
        except Exception as exc:  # noqa: BLE001 —— 工作区是隔离面，失败不阻断报告生成
            await log.awarning("report workspace draft failed", error=str(exc))
    return {
        "report_id": str(report.id), "revision": revision.revision_no,
        "content_sha": revision.content_sha, "batch_id": batch["batch_id"],
        "generated_by": generated_by, "degraded": revision.degraded,
        "degraded_reason": revision.degraded_reason, "run_id": str(run.id),
        "fact_bundle_id": str(bundle.id), "period": {"start": start.isoformat(), "end": end.isoformat()},
        "workspace": workspace,
    }


__all__ = ["AGENT_ID", "SKILL_ID", "generate_weekly_report"]
