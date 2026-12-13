"""AI 会话透明面（HM1，AI_HARNESS_MIGRATION_DESIGN §3.1）：事件回放 + fork 分支。

- GET /ai/sessions/{sid}/events：本成员会话的 append-only 事件序列（审计/回放/fork 寻址）。
- POST /ai/sessions/{sid}/fork：从 at_seq 前缀继承出新会话——复制 [0..at_seq] 事件
  （payload.inherited=true，seq 保持原值）+ 合成 SESSION_FORK 标记；原会话不变。
  业务场景：同一客户多方案并行推演（报价 A/B、条款变体）、投诉处理演练。

写路径全部经 SessionEventRecorder 单一咽喉（直接 INSERT 由 check_contracts 断言禁止）。
"""

from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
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


class SessionTitleBody(BaseModel):
    title: str = Field(min_length=1, max_length=128, description="会话标题")


@router.get("")
async def list_sessions(q: str | None = Query(default=None, max_length=100),
                        limit: int = Query(default=20, ge=1, le=50),
                        offset: int = Query(default=0, ge=0),
                        session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """CC9 会话列表/搜索（只读 `ai_session_index` 投影；按成员隔离）。"""
    from modules.identity.service import is_flag_on

    if not await is_flag_on(principal.tenant_id, "ff_session_index"):
        return {"code": "OK", "data": {"sessions": [], "enabled": False,
                                       "note": "会话索引未开启（ff_session_index）"}}
    keyword = (q or "").strip()
    params = {"t": principal.tenant_id, "m": principal.membership_id,
              "limit": limit, "offset": offset}
    where = "tenant_id = :t AND membership_id = :m AND deleted_at IS NULL"
    if keyword:
        where += " AND (title ILIKE :like OR summary ILIKE :like)"
        params["like"] = f"%{keyword}%"
    rows = (await session.execute(text(
        f"SELECT session_id, title, summary, status, last_message_at, last_seq "
        f"FROM ai_session_index WHERE {where} "
        f"ORDER BY last_message_at DESC NULLS LAST, session_id DESC "
        f"LIMIT :limit OFFSET :offset"
    ), params)).mappings().all()
    return {"code": "OK", "data": {
        "sessions": [{
            "session_id": r["session_id"], "title": r["title"], "summary": r["summary"],
            "status": r["status"],
            "last_message_at": r["last_message_at"].isoformat() if r["last_message_at"] else None,
            "last_seq": int(r["last_seq"] or 0),
        } for r in rows],
        "enabled": True,
        "query": keyword,
        "limit": limit, "offset": offset,
    }}


@router.post("/{session_id}/title")
async def set_session_title(session_id: str, body: SessionTitleBody,
                            session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    """CC9 会话重命名：只改投影标题；事件表不变（标题不是事实源）。"""
    from modules.identity.service import is_flag_on

    if not await is_flag_on(principal.tenant_id, "ff_session_index"):
        raise HTTPException(status_code=404, detail={"code": "SESSION.INDEX_DISABLED",
                                                     "message": "会话索引未开启"})
    res = await session.execute(text(
        "UPDATE ai_session_index SET title = :title, "
        "tsv = to_tsvector('simple', :title || ' ' || summary), "
        "gmt_modify_time = now() "
        "WHERE tenant_id = :t AND membership_id = :m AND session_id = :sid AND deleted_at IS NULL"
    ), {"title": body.title.strip(), "t": principal.tenant_id,
        "m": principal.membership_id, "sid": session_id})
    if not res.rowcount:
        raise HTTPException(status_code=404, detail={"code": "SESSION.NOT_FOUND",
                                                     "message": "会话不存在或不属于当前成员"})
    await session.commit()
    return {"code": "OK", "data": {"session_id": session_id, "title": body.title.strip()}}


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
        "last_seq": events[-1].seq,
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
