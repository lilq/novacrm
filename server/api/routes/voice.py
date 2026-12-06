"""语音 Agent（V3-P2-1）：音频/文本 → 转写 → 意图 → 只读检索或任务 Plan → 组件。"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.ledger import AgentRun
from ai.plan_service import create_plan
from ai.ui_protocol import build_component
from infra import storage
from infra.db import provide_session
from infra.snowflake import new_id
from modules.identity.service import PrincipalContext, is_flag_on
from modules.kb.models import SysFile
from modules.voice.agent import run_agent
from modules.voice.models import AiVoiceSession

from ..deps import actor_of, ensure_ai_live, require_principal

router = APIRouter(prefix="/ai/voice", tags=["voice"])


class VoiceBody(BaseModel):
    text: str | None = Field(default=None, min_length=2, max_length=1000)
    file_id: int | None = None


@router.post("/agent")
async def voice_agent(body: VoiceBody, session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """语音助手：优先接受已转写文本；传 file_id 时走既有 ASR（失败显式 pending，不外发云端）。"""
    await ensure_ai_live(principal)
    transcript = (body.text or "").strip()
    hint = None
    if not transcript and body.file_id:
        if not await is_flag_on(principal.tenant_id, "ff_asr"):
            raise HTTPException(status_code=403, detail={"code": "VOICE.DISABLED",
                                                         "message": "语音转写未开启（ff_asr）"})
        sf = (await session.execute(select(SysFile).where(
            SysFile.id == body.file_id, SysFile.tenant_id == principal.tenant_id,
            SysFile.deleted_at.is_(None)))).scalar_one_or_none()
        if sf is None:
            raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
        raw = storage.get_object_raw(sf.storage_key) if sf.storage_key else None
        if not raw:
            raise HTTPException(status_code=404, detail={"code": "VOICE.FILE_MISSING"})
        from modules.crm.voice_notes import transcribe_audio

        try:
            transcript, hint, _speakers = await asyncio.to_thread(
                transcribe_audio, raw, sf.file_name or "audio.wav")
        except Exception as exc:
            raise HTTPException(status_code=503, detail={
                "code": "VOICE.ASR_PENDING", "message": f"转写暂不可用：{str(exc)[:120]}"}) from exc
    if not transcript:
        raise HTTPException(status_code=422, detail={"code": "VOICE.EMPTY",
                                                     "errors": ["text 与 file_id 至少给一个"]})

    sid = new_id()
    out = await run_agent(session, tenant_id=principal.tenant_id, user_id=principal.user_id,
                          transcript=transcript, caller_tokens=list(principal.caller_tokens))
    plan_id = None
    components = []
    try:
        if out.get("intent") == "create_task" and out.get("task"):
            uid, uname = actor_of(principal)
            plan = await create_plan(
                session, tenant_id=principal.tenant_id, agent_id="a3_project", run_id=None,
                on_behalf=principal.membership_id, op="task.create",
                target_type="voice_session", target_id=str(sid),
                diff={**out["task"],
                      "args": dict(out["task"]),
                      "tool_call": {"tool_id": "crm.task.create", "args": dict(out["task"])},
                      "source": "voice_agent", "transcript": transcript[:200]},
                reason="语音助手任务提案", proposed_by=uid, proposed_name=uname,
                current_values=None, skill_version="voice.agent@v1", model=None)
            plan_id = plan["plan_id"]
            components.append(build_component("plan", {
                "op": "task.create", "diff": out["task"], "plan_id": plan_id}))
        elif out.get("citations"):
            components.append(build_component("citations", {"items": out["citations"]}))
        else:
            components.append(build_component("suggestion", {
                "title": "语音助手", "conclusion": out.get("answer")}))
    except ValueError:
        components = []

    # 轨迹记账：语音会话进 agent_runs（turn=1，工具步骤=意图判定），供 AI 质量页回查
    run_id = new_id()
    session.add(AgentRun(
        id=run_id, tenant_id=principal.tenant_id, agent_id="m0_copilot", skill="voice.agent",
        skill_version="v1", trigger="user", queue_class="interactive",
        status=1 if not out.get("degraded") else 2, turns=1,
        tool_calls=[{"tool": "voice.intent", "ok": True, "n": 1, "intent": out.get("intent")}],
        trace_id=None, tokens_in=0, tokens_out=0, cost=0.0, model=out.get("model"),
        latency_ms=None, degraded=bool(out.get("degraded")),
        error=None if not out.get("degraded") else "voice_degraded",
        creator_id=principal.user_id, creator_name=principal.realname))
    row = AiVoiceSession(
        id=sid, tenant_id=principal.tenant_id, user_id=principal.user_id, file_id=body.file_id,
        transcript=transcript, intent=out.get("intent"), answer=out.get("answer"),
        plan_id=int(plan_id) if plan_id else None, components=components,
        status="degraded" if out.get("degraded") else "ok",
        creator_id=principal.user_id, creator_name=principal.realname)
    session.add(row)
    await session.commit()
    return {"code": "OK", "data": {"session_id": str(sid), "run_id": str(run_id),
                                   "transcript": transcript,
                                   "asr_hint": hint, "intent": out.get("intent"),
                                   "answer": out.get("answer"), "plan_id": plan_id,
                                   "components": components, "degraded": bool(out.get("degraded"))}}


@router.get("/sessions")
async def voice_sessions(limit: int = 20, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    rows = (await session.execute(select(AiVoiceSession).where(
        AiVoiceSession.tenant_id == principal.tenant_id, AiVoiceSession.user_id == principal.user_id,
        AiVoiceSession.deleted_at.is_(None)).order_by(AiVoiceSession.id.desc())
        .limit(max(1, min(limit, 100))))).scalars().all()
    return {"code": "OK", "data": {"items": [
        {"id": str(r.id), "transcript": r.transcript, "intent": r.intent, "answer": r.answer,
         "plan_id": str(r.plan_id) if r.plan_id else None, "status": r.status,
         "time": r.gmt_create_time} for r in rows]}}
