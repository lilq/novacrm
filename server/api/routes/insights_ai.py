"""D-05 补全项路由（组装层）：POST /ai/insights/{kind}——五个能力的统一入口。

kind ∈ approval_flow_draft / perf_comment / customer_segments / win_loss_attribution /
group_material_brief。全部只读解读（草案/评语/建议）——生效/保存一律人工；
产出落 ai_derived（kind=insights.{kind}）+ AgentRun 记账（a9/a6/a8/a7 按能力归属）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text as _t
from sqlalchemy.ext.asyncio import AsyncSession

from ai.gateway import KillSwitchActive, check_kill_switch
from ai.ledger import AgentRun
from infra.db import provide_session
from infra.llm_gateway import LlmUnavailable
from infra.snowflake import new_id
from modules.identity.service import PrincipalContext, is_flag_on
from modules.insights import d5

from ..deps import actor_of, require_principal

router = APIRouter(prefix="/ai/insights", tags=["insights"])

# kind → (agent, skill, 说明)
KINDS = {
    "approval_flow_draft": ("a6_approval", "approval.flow_draft", "审批流配置草案（人确认后经 PUT /approvals/flows 生效）"),
    "perf_comment": ("a8_coach", "perf.comment_draft", "考核评语草稿（经理确认后保存）"),
    "customer_segments": ("a4_intel", "customer.segment", "客户分群解读（规则打分——LLM 不评分）"),
    "win_loss_attribution": ("a7_analyst", "report.attribution", "赢输归因聚合解读"),
    "group_material_brief": ("a7_analyst", "group.material_brief", "集团材料摘要卡（脱敏聚合——决定仍由人）"),
}


class InsightBody(BaseModel):
    biz_type: str = Field(default="contract", max_length=32)       # approval_flow_draft 用
    request_nl: str = Field(default="", max_length=2000)           # approval_flow_draft 用
    member_name: str = Field(default="", max_length=64)            # perf_comment 用
    group_tenant_id: int | None = None                             # group_material_brief 用（集团身份）


@router.post("/{kind}")
async def insight(kind: str, body: InsightBody, session: AsyncSession = Depends(provide_session),
                  principal: PrincipalContext = Depends(require_principal)):
    if kind not in KINDS:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND",
                                                     "message": f"kind 须为 {sorted(KINDS)}"})
    agent_id, skill_id, hint = KINDS[kind]
    if not await is_flag_on(principal.tenant_id, "ff_tools"):
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED"})
    try:
        async def _flag_checker(tenant_id, key):
            return await is_flag_on(tenant_id, key)

        await check_kill_switch(_flag_checker, tenant_id=principal.tenant_id)
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效中"}) from exc
    from ai.skill_registry import try_resolve_skill

    spec = await try_resolve_skill(session, principal.tenant_id, skill_id)
    if spec is not None:
        skill_body, skill_version = spec.body, spec.version
        skill_data_class = spec.max_data_class
    else:
        skill_body, skill_version, skill_data_class = None, "unknown", None

    try:
        if kind == "approval_flow_draft":
            if len(body.request_nl.strip()) < 4:
                raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID",
                                                             "message": "请用一句话描述配置诉求（≥4 字）"})
            out = await d5.approval_flow_draft(session, principal.tenant_id, body.biz_type,
                                               body.request_nl.strip(), skill_body=skill_body,
                                               skill_version=skill_version,
                                               skill_data_class=skill_data_class)
        elif kind == "perf_comment":
            if not body.member_name.strip():
                raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "message": "member_name 必填"})
            out = await d5.perf_comment(session, principal.tenant_id, body.member_name.strip(),
                                        skill_body=skill_body, skill_version=skill_version,
                                        skill_data_class=skill_data_class)
        elif kind == "customer_segments":
            out = await d5.customer_segments(session, principal.tenant_id,
                                             skill_body=skill_body, skill_version=skill_version,
                                             skill_data_class=skill_data_class)
        elif kind == "win_loss_attribution":
            out = await d5.win_loss_attribution(session, principal.tenant_id,
                                                skill_body=skill_body, skill_version=skill_version,
                                                skill_data_class=skill_data_class)
        else:  # group_material_brief
            gtid = body.group_tenant_id or principal.tenant_id
            out = await d5.group_material_brief(session, gtid, skill_body=skill_body,
                                                skill_version=skill_version,
                                                skill_data_class=skill_data_class)
    except LlmUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": "LLM.UNAVAILABLE",
                                                     "message": "模型暂不可用，请稍后重试"}) from exc

    uid, uname = actor_of(principal)
    payload = {k: v for k, v in out.items() if k not in ("usage", "model")}
    obj_type, obj_id = ("crm_customer" if kind == "customer_segments" else "tenant"), 0
    await session.execute(_t(
        "DELETE FROM ai_derived WHERE tenant_id = :t AND obj_type = :ot AND obj_id = :oid AND kind = :k"),
        {"t": principal.tenant_id, "ot": obj_type, "oid": obj_id, "k": f"insights.{kind}"})
    await session.execute(_t(
        "INSERT INTO ai_derived (id, tenant_id, obj_type, obj_id, kind, value, evidence, confidence, "
        "skill_id, skill_version, agent_id, run_id, model, source_trust, actor_type, creator_id, creator_name, "
        "gmt_create_time) VALUES (:id, :t, :ot, :oid, :k, CAST(:v AS jsonb), CAST(:e AS jsonb), 0.85, "
        ":sid, :sv, :ag, :rid, :m, 'auto_derived', 2, :c, :cn, now())"),
        {"id": new_id(), "t": principal.tenant_id, "ot": obj_type, "oid": obj_id, "k": f"insights.{kind}",
         "v": __import__("json").dumps(payload, ensure_ascii=False, default=str),
         "e": __import__("json").dumps({"hint": hint}, ensure_ascii=False),
         "sid": skill_id, "sv": skill_version, "ag": agent_id, "rid": new_id(), "m": out.get("model"),
         "c": uid, "cn": uname})
    usage = out.get("usage") or {}
    session.add(AgentRun(id=new_id(), tenant_id=principal.tenant_id, agent_id=agent_id,
                         skill=skill_id, skill_version=skill_version, trigger="web_ui",
                         queue_class="interactive", status=1, turns=1,
                         tokens_in=usage.get("tokens_in") or 0, tokens_out=usage.get("tokens_out") or 0,
                         model=out.get("model"), endpoint_id=None, latency_ms=None, first_token_ms=None,
                         degraded=False, tool_calls=[], creator_id=uid, creator_name=uname))
    await session.commit()
    return {"code": "OK", "data": {"kind": kind, "ai_generated": True, **payload}}
