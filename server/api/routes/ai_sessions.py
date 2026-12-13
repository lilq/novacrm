"""AI 会话透明面（HM1，AI_HARNESS_MIGRATION_DESIGN §3.1）：事件回放 + fork 分支。

- GET /ai/sessions/{sid}/events：本成员会话的 append-only 事件序列（审计/回放/fork 寻址）。
- POST /ai/sessions/{sid}/fork：从 at_seq 前缀继承出新会话——复制 [0..at_seq] 事件
  （payload.inherited=true，seq 保持原值）+ 合成 SESSION_FORK 标记；原会话不变。
  业务场景：同一客户多方案并行推演（报价 A/B、条款变体）、投诉处理演练。

写路径全部经 SessionEventRecorder 单一咽喉（直接 INSERT 由 check_contracts 断言禁止）。
"""

from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai.runlog.session_recorder import KIND_SESSION_FORK, SessionEventRecorder
from infra.db import provide_session
from modules.identity.service import PrincipalContext

from ..deps import require_principal

router = APIRouter(prefix="/ai/sessions", tags=["ai-sessions"])

_FORK_ID_MAX = 64


class SessionForkBody(BaseModel):
    at_seq: int = Field(ge=1, description="分叉点：继承源会话 [1..at_seq] 前缀")
    title: str | None = Field(default=None, max_length=128, description="新会话标题（可选）")


class SessionChannelBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000, description="插话（steer）/ 背景补充（inject）")


@router.post("/{session_id}/steer", status_code=202)
async def session_steer(session_id: str, body: SessionChannelBody,
                        principal: PrincipalContext = Depends(require_principal)):
    """HM11 steer：向运行中的多步任务投递插话（最近 step 边界生效，改变任务走向）。

    单轮流式答疑无 step 边界——排队消息在下一轮受理生效（诚实口径）。
    """
    from infra.session_channels import push

    queued = await push(principal.tenant_id, session_id, "steer", body.text)
    return {"code": "OK", "data": {"session_id": session_id, "queued": queued,
                                   "note": "在最近 step 边界生效（multi-step run）"}}


@router.post("/{session_id}/inject", status_code=202)
async def session_inject(session_id: str, body: SessionChannelBody,
                         principal: PrincipalContext = Depends(require_principal)):
    """HM11 inject：注入背景上下文（不唤醒、不触发执行，只进后续装配）。"""
    from infra.session_channels import push

    queued = await push(principal.tenant_id, session_id, "inject", body.text)
    return {"code": "OK", "data": {"session_id": session_id, "queued": queued,
                                   "note": "背景补充：下一轮装配可见，不触发新 turn"}}


@router.get("/{session_id}/events")
async def session_events(session_id: str, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """本成员会话事件序列（append-only 事实面；跨租户/跨成员读 = 404，RLS 双保险）。"""
    from ai.runlog.session_fold import derive_messages

    rec = SessionEventRecorder(tenant_id=principal.tenant_id,
                               membership_id=principal.membership_id,
                               session_id=session_id, session=session, backend="on")
    events = await rec.load_events()
    if not events:
        raise HTTPException(status_code=404, detail={"code": "SESSION.NOT_FOUND",
                                                     "message": "会话不存在或无事件"})
    view = derive_messages(events)
    return {"code": "OK", "data": {
        "session_id": session_id,
        "event_count": len(events),
        "visible_messages": len(view.messages),
        "summary": view.summary[:600],
        "events": [{"seq": e.seq, "kind": e.kind, "payload": e.payload,
                    "ts": e.ts.isoformat() if e.ts else None} for e in events],
    }}


@router.post("/{session_id}/fork", status_code=201)
async def session_fork(session_id: str, body: SessionForkBody,
                       session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """从 at_seq 前缀继承出新会话（fork）：原会话不变；子会话可独立续谈。"""
    rec = SessionEventRecorder(tenant_id=principal.tenant_id,
                               membership_id=principal.membership_id,
                               session_id=session_id, session=session, backend="on")
    events = await rec.load_events()
    if not events:
        raise HTTPException(status_code=404, detail={"code": "SESSION.NOT_FOUND",
                                                     "message": "会话不存在或无事件"})
    prefix = [e for e in events if e.seq <= body.at_seq]
    if not prefix:
        raise HTTPException(status_code=422, detail={"code": "SESSION.FORK_SEQ_INVALID",
                                                     "message": f"at_seq={body.at_seq} 超出会话范围"
                                                     f"（max_seq={events[-1].seq}）"})
    last = max(e.seq for e in prefix)
    new_sid = f"fork-{uuid4().hex[:28]}"[:_FORK_ID_MAX]
    child = SessionEventRecorder(tenant_id=principal.tenant_id,
                                 membership_id=principal.membership_id,
                                 session_id=new_sid, session=session, backend="on")
    for e in prefix:
        payload = dict(e.payload or {})
        payload["inherited"] = True
        await child.append(e.kind, payload, seq=e.seq, data_class=e.data_class,
                           trace_id=e.trace_id)
    await child.append(KIND_SESSION_FORK, {
        "forked_from": session_id, "at_seq": last, "title": body.title,
        "copied_events": len(prefix),
    }, seq=last + 1)
    await session.commit()
    return {"code": "OK", "data": {"session_id": new_sid, "forked_from": session_id,
                                   "at_seq": last, "copied_events": len(prefix)}}
