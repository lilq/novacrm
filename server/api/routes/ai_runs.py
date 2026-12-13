"""CC7 run 内问答 API：读取待回答问题、提交回答并恢复 run。

语义（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §3.2）：
- 提问后 run 状态=4（挂起），问题卡数据在 `agent_runs.context.pending_question`；
- 回答落 `QUESTION_ANSWERED` 事件（只存 digest/选项序号，不存正文）并调用 `resume_run`；
- 无回答超时由 `expire_pending_questions` 以 RUN_FAILED(QUESTION_TIMEOUT) 收口；
- 答案按 Z7（数据）处理：不提升权限、不解除污点、不改变工具白名单。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.ledger import AgentRun
from ai.questions import (answered_payload, expire_pending_questions, validate_answer)
from ai.runlog.events import KIND_QUESTION_ANSWERED, KIND_RUN_RESUMED
from infra.db import provide_session
from modules.identity.service import PrincipalContext

from ..deps import require_principal

router = APIRouter(prefix="/ai", tags=["ai-runs"])


class AnswerBody(BaseModel):
    answer: str = Field(default="", max_length=2000, description="自由文本回答")
    option_index: int | None = Field(default=None, ge=0, le=3, description="选项序号（0 起）")


async def _ask_enabled(tenant_id: int) -> bool:
    from modules.identity.service import is_flag_on

    return await is_flag_on(tenant_id, "ff_ask_user")


async def _load_run(session: AsyncSession, tenant_id: int, run_id: int) -> AgentRun:
    row = (await session.execute(select(AgentRun).where(
        AgentRun.id == run_id, AgentRun.tenant_id == tenant_id,
        AgentRun.deleted_at.is_(None)))).scalars().first()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "RUN.NOT_FOUND"})
    return row


@router.get("/runs/{run_id}/question")
async def pending_question(run_id: int, session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    """待回答问题卡（挂起态）；已回答/超时返回 answered=false。"""
    if not await _ask_enabled(principal.tenant_id):
        raise HTTPException(status_code=404, detail={"code": "ASK.DISABLED"})
    await expire_pending_questions(session, principal.tenant_id)
    row = await _load_run(session, principal.tenant_id, run_id)
    ctx = dict(row.context or {})
    pending = ctx.get("pending_question")
    return {"code": "OK", "data": {
        "run_id": str(row.id), "status": row.status,
        "answered": not bool(pending), "question": pending,
        "timed_out": bool(ctx.get("question_timeout")),
        "answer_count": len(ctx.get("answers") or []),
    }}


@router.post("/runs/{run_id}/answers")
async def answer_question(run_id: int, body: AnswerBody,
                          session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """提交回答：QUESTION_ANSWERED + RUN_RESUMED，run 回到运行态（0）。"""
    if not await _ask_enabled(principal.tenant_id):
        raise HTTPException(status_code=404, detail={"code": "ASK.DISABLED"})
    await expire_pending_questions(session, principal.tenant_id)
    row = await _load_run(session, principal.tenant_id, run_id)
    ctx = dict(row.context or {})
    pending = ctx.get("pending_question")
    if not pending:
        raise HTTPException(status_code=409, detail={"code": "ASK.NOT_PENDING",
                                                     "message": "该 run 没有待回答问题（已回答或已超时）"})
    if row.status != 4:
        raise HTTPException(status_code=409, detail={"code": "RUN.NOT_SUSPENDED",
                                                     "message": f"run 状态 {row.status} 不是挂起态"})
    try:
        answer, option_index = validate_answer(
            body.answer, options=list(pending.get("options") or []),
            option_index=body.option_index, allow_free_text=bool(pending.get("allow_free_text", True)))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "ASK.INVALID_ANSWER",
                                                     "message": str(exc)}) from exc

    from ai.runlog.recorder import RunRecorder

    rec = RunRecorder(tenant_id=principal.tenant_id, run_id=int(row.id),
                      trace_id=row.trace_id or "", session=session, backend="shadow")
    payload = answered_payload(answer, option_index=option_index, answered_by=principal.user_id)
    await rec.append(KIND_QUESTION_ANSWERED, payload)
    # resume：有事件流走 resume_run（重放+校验+落事实）；无事件流（shadow off 期）直接落事实
    events = await _load_run_events(session, principal.tenant_id, int(row.id))
    if events:
        from ai.runlog.resume import ResumeError, resume_run_from

        try:
            await resume_run_from(events, rec, value={
                "answer_digest": payload["answer_digest"],
                "answered_by": principal.user_id, "option_index": option_index})
        except ResumeError:
            await rec.append(KIND_RUN_RESUMED, {
                "answer_digest": payload["answer_digest"],
                "answered_by": principal.user_id, "note": "run 事件不足，按行状态恢复"})
    else:
        await rec.append(KIND_RUN_RESUMED, {
            "answer_digest": payload["answer_digest"],
            "answered_by": principal.user_id, "replayed_events": 0})

    answers = list(ctx.get("answers") or [])
    answers.append({"answer": answer, "option_index": option_index,
                    "question": pending.get("question"), "call_id": pending.get("call_id"),
                    "answered_by": principal.user_id, **payload})
    ctx.pop("pending_question", None)
    ctx["answers"] = answers[-5:]
    row.context = ctx
    row.status = 0
    row.degraded = False
    row.error = None
    await session.commit()
    # CC7 续跑：计划执行 run 拿到答案后继续（restart-with-answers，写仍逐笔转 Plan 提案）。
    # 续跑失败不影响答案事实（已提交）；前端可再点执行。
    continued: dict | None = None
    if ctx.get("plan_run_id"):
        from ai.planning.executor import execute_approved_plan

        try:
            out = await execute_approved_plan(
                session, tenant_id=principal.tenant_id, execute_run_id=int(row.id),
                user_id=principal.user_id, realname=principal.realname,
                permissions=principal.permissions, data_scope=principal.data_scope,
                resume=True)
            await session.commit()
            continued = {"ok": out["ok"], "suspended": bool(out.get("suspended")),
                         "summary": out.get("summary") or ""}
        except Exception as exc:  # noqa: BLE001 —— 答案已落事实，续跑失败只降级提示
            await session.rollback()
            continued = {"ok": False, "error": str(exc)[:200]}
    return {"code": "OK", "data": {
        "run_id": str(row.id), "status": "running", "resumed": True,
        "answer_digest": payload["answer_digest"], "option_index": option_index,
        "continued": continued,
        "note": "run 已恢复；后续执行由持有该 run 的执行器继续（状态=0）",
    }}


async def _load_run_events(session: AsyncSession, tenant_id: int, run_id: int) -> list:
    from ai.runlog.resume import load_events

    try:
        return await load_events(session, run_id, tenant_id)
    except Exception:  # noqa: BLE001 —— 事件缺失按无事件流处理（行状态恢复）
        return []
