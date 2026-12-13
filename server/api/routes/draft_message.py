"""话术/邮件起草路由（C-R08；组装层——modules 禁 import ai 的合法通道）。

POST /ai/draft-message：scene + 事实包参数 → 记忆偏好（modules.memory 预鉴权 fail-closed）
→ LLM 起草（mail.draft SKILL）→ 草稿落 ai_derived（kind=draft.{scene}，AI 标识由前端渲染）
→ 返回可编辑草稿。**发送一律人工〔R50〕：本路由不出站、不建任务、不写业务对象**。
LLM 不可用 → 系统模板降级显式（degraded=true，不静默）。
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai.gateway import KillSwitchActive, check_kill_switch
from ai.ledger import AgentRun
from infra.db import provide_session
from infra.llm_gateway import LlmUnavailable
from infra.snowflake import new_id
from modules.crm.draft_ai import (AGENT_ID, SKILL_ID, draft_message, fallback_template,
                                  memory_preferences, receivable_factpack)
from modules.identity.service import PrincipalContext, is_flag_on
from sqlalchemy import text as _t

from ..deps import actor_of, require_principal

router = APIRouter(prefix="/ai", tags=["draft-message"])


class DraftBody(BaseModel):
    scene: str = Field(pattern=r"^(payment_remind|followup|mail)$")
    receivable_id: int | None = None          # scene=payment_remind 必填（催收事实包）
    customer_id: int | None = None            # 记忆偏好锚点
    context: dict = Field(default_factory=dict)   # followup/mail 的自由上下文（opp_name/topic 等）
    tone: str = Field(default="专业", max_length=20)


@router.post("/draft-message")
async def draft_message_api(body: DraftBody, session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    if not await is_flag_on(principal.tenant_id, "ff_ai_capture"):
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED",
                                                     "message": "AI 起草未开启（与智能录入共用开关）"})
    if body.scene == "payment_remind" and not body.receivable_id:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID",
                                                     "message": "催收话术须提供 receivable_id"})
    # check_kill_switch 的 flag_checker 契约为 (tenant_id, key) 位置参数——
    # 此前 lambda **kw 只收关键字参数，收到位置实参即 TypeError → /ai/draft-message 全量 500。
    async def _flag_checker(tenant_id, key):
        return await is_flag_on(tenant_id, key)

    try:
        await check_kill_switch(_flag_checker, tenant_id=principal.tenant_id)
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效中"}) from exc
    uid, uname = actor_of(principal)
    # 事实包（scene 决定）：催收 = 回款账龄（规则算）；跟进/邮件 = 调用方上下文
    if body.scene == "payment_remind":
        factpack = await receivable_factpack(session, principal.tenant_id, body.receivable_id)  # type: ignore[arg-type]
        if not factpack:
            raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    else:
        factpack = dict(body.context)
    memories = await memory_preferences(session, principal, body.customer_id)
    from ai.skill_registry import try_resolve_skill

    spec = await try_resolve_skill(session, principal.tenant_id, SKILL_ID, agent_id=AGENT_ID)
    skill_body = spec.body if spec else None
    try:
        out = await draft_message(session, principal.tenant_id, scene=body.scene, factpack=factpack,
                                  memories=memories, tone=body.tone, skill_body=skill_body,
                                  skill_version=spec.version if spec else "unknown",
                                  skill_data_class=spec.max_data_class if spec else None)
        degraded = False
    except (LlmUnavailable, ValueError):
        out = fallback_template(body.scene, factpack)  # 模板降级显式（ADR-033 不静默）
        degraded = True
    # 草稿落派生层（kind=draft.{scene}；同用户同场景覆盖旧草稿）
    await session.execute(_t(
        "DELETE FROM ai_derived WHERE tenant_id = :t AND obj_type = 'draft' AND obj_id = :u AND kind = :k"),
        {"t": principal.tenant_id, "u": uid, "k": f"draft.{body.scene}"})
    await session.execute(_t(
        "INSERT INTO ai_derived (id, tenant_id, obj_type, obj_id, kind, value, evidence, confidence, "
        "skill_id, skill_version, agent_id, run_id, model, source_trust, actor_type, creator_id, creator_name, "
        "gmt_create_time) VALUES (:id, :t, 'draft', :u, :k, CAST(:v AS jsonb), CAST(:ev AS jsonb), :cf, "
        ":sk, 'v1', :ag, :rid, :m, 'auto_derived', 2, :c, :cn, now())"),
        {"id": new_id(), "t": principal.tenant_id, "u": uid, "k": f"draft.{body.scene}",
         "v": json.dumps({"subject": out["subject"], "body": out["body"], "tone": body.tone},
                         ensure_ascii=False, default=str),
         "ev": json.dumps({"references": out["references"], "factpack": factpack},
                          ensure_ascii=False, default=str),
         "cf": 0.0 if degraded else 0.8, "sk": SKILL_ID, "ag": AGENT_ID, "rid": new_id(),
         "m": out.get("model"), "c": uid, "cn": uname})
    session.add(AgentRun(id=new_id(), tenant_id=principal.tenant_id, agent_id=AGENT_ID, skill=SKILL_ID,
                         skill_version=spec.version if spec else "unknown",
                         trigger="web_ui", queue_class="interactive",
                         status=1, turns=1, tokens_in=out.get("usage", {}).get("tokens_in") or 0,
                         tokens_out=out.get("usage", {}).get("tokens_out") or 0,
                         model=out.get("model"), endpoint_id=None, latency_ms=None, first_token_ms=None,
                         degraded=degraded, tool_calls=[], creator_id=uid, creator_name=uname))
    if await is_flag_on(principal.tenant_id, "ff_collab_metrics"):
        from modules.insights import provenance

        await provenance.record(
            session, principal.tenant_id, obj_type="ai_draft", obj_id=uid,
            field_name=f"draft.{body.scene}.body", ai_generated=not degraded,
            human_edited=False, after=out["body"][:2000], skill_id=SKILL_ID,
            skill_version=spec.version if spec else "unknown", model=out.get("model"),
            actor=(uid, uname))
    await session.commit()
    return {"code": "OK", "data": {"scene": body.scene, "subject": out["subject"], "body": out["body"],
                                   "references": out["references"], "degraded": degraded,
                                   "ai_generated": not degraded,
                                   "note": "草稿可编辑——发送由人工执行〔R50〕，AI 不出站"}}
