"""记忆自动抽取的事件入口（P0-1；api 层：可组合 modules/worker/infra）。

设计口径（MEMORY §6 / W2）：成员消息在**会话型 run 结束**后经 outbox 事件
`memory.extract_requested` 异步抽取。这里只落事件（与业务写入同事务），真正入队由
scheduler 的 memory_outbox_job 轮询投递——进程崩溃/队列暂不可用不会丢失。

触发面：
- 聊天答疑：页面上下文含已授权对象锚点时，把用户原话作为候选输入（提问式文本不算）
- 跟进/拜访记录：新建 activity 时把 content 与关联对象作为候选输入
- 手动抽取 API 仍保留（即时入队，不经过 outbox）
"""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from infra.cache import get_valkey
from infra.log import get_logger
from infra.memory_context import anchors_from_context, memory_eligible_text
from infra.outbox import DomainEvent
from infra.snowflake import new_id

log = get_logger("memory.jobs")

AUTO_DEDUPE_TTL_S = 24 * 3600
OUTBOX_TENANTS_KEY = "memory:outbox:tenants"


def _dedupe_key(tenant_id: int, user_id: int, text: str) -> str:
    return (f"memory:autoextract:{tenant_id}:{user_id}:"
            f"{hashlib.sha256(text.strip().encode()).hexdigest()[:16]}")


async def add_extract_event(session: AsyncSession, *, tenant_id: int, user_id: int, text: str,
                            anchors: list[dict], source: str, run_id: int | None = None,
                            membership_id: int | None = None,
                            source_run_id: int | None = None) -> bool:
    """在调用方事务内落 `memory.extract_requested` 事件；返回是否落库（去重/门槛不过 → False）。"""
    if not text or not anchors or not memory_eligible_text(text):
        return False
    from modules.identity.service import is_flag_on, is_flag_value

    if not await is_flag_on(tenant_id, "ff_memory"):
        return False
    # CC18：自动抽取只在「决策/偏好/纠正/承诺」信号出现时触发（flag off 保持旧行为）
    try:
        if await is_flag_value(tenant_id, "ff_memory_autoconsolidate") in ("on", True):
            from ai.context.memory_extract import should_extract

            if not should_extract(text):
                return False
    except Exception:  # noqa: BLE001 —— 开关读取失败按旧行为（不阻断记忆链路）
        pass
    try:  # 同一段文本 24h 内只抽取一次（聊天重试/双端同时发送不重复计费）
        if not await get_valkey().set(_dedupe_key(tenant_id, user_id, text), "1", ex=AUTO_DEDUPE_TTL_S, nx=True):
            return False
    except Exception as exc:  # 缓存不可用：宁可多抽一次，也不丢记忆（worker 侧按 run 幂等）
        await log.awarning("memory autoextract dedupe unavailable", error=str(exc))
    rid = int(run_id or new_id())
    # 抽取 run 与事件同事务落库：worker 的终态回写/审计/成本归因都有对应 agent_runs 行
    from ai.ledger import AgentRun

    try:
        from ai.skill_registry import resolve_skill

        resolved = await resolve_skill(session, tenant_id, "memory.extract", agent_id="a8_coach")
        skill_version = resolved.version
    except Exception:  # skill 注册表不可用：仍允许抽取（worker 会再解析一次，失败即任务失败）
        skill_version = "v1"
    session.add(AgentRun(
        id=rid, tenant_id=tenant_id, agent_id="a8_coach", skill="memory.extract",
        skill_version=skill_version, trigger=source, queue_class="batch", status=0,
        on_behalf=membership_id or user_id, creator_id=user_id, creator_name=f"成员{user_id}",
        context={"source": source, "anchors": anchors,
                 "source_run_id": str(source_run_id) if source_run_id else None},
    ))
    session.add(DomainEvent(
        id=new_id(), tenant_id=tenant_id, event_type="memory.extract_requested",
        actor=f"user:{user_id}", payload_ref={
            "run_id": str(rid), "user_id": user_id, "text": text,
            "anchors": anchors, "source": source,
            "source_run_id": str(source_run_id) if source_run_id else None,
        },
        occurred_at=datetime.now(UTC),
    ))
    try:  # 只让调度器扫描有事件的租户（否则每分钟扫全部租户）；失败退回全量扫描
        await get_valkey().sadd(OUTBOX_TENANTS_KEY, str(tenant_id))
    except Exception:  # noqa: S110
        pass
    return True


async def emit_chat_extract_event(*, tenant_id: int, user_id: int, membership_id: int, text: str,
                                  context: dict | None, chat_run_id: int | None = None) -> bool:
    """聊天答疑成功后调用（独立事务；失败只告警，不影响已送达的回答）。

    chat_run_id 只作为来源关联写入 context；抽取本身是**独立的 agent_run**（不能复用聊天 run id）。"""
    anchors = anchors_from_context(context)
    if not anchors:
        return False
    try:
        from infra.db import tenant_session

        async with tenant_session(tenant_id) as session:
            ok = await add_extract_event(session, tenant_id=tenant_id, user_id=user_id, text=text,
                                         anchors=anchors, source="chat",
                                         membership_id=membership_id, source_run_id=chat_run_id)
            if ok:
                await session.commit()
            return ok
    except Exception as exc:
        await log.awarning("chat memory extract event failed", tenant_id=tenant_id, error=str(exc))
        return False


def activity_anchors(activity_type: int, activity_type_id: int) -> list[dict]:
    """activity_type：1 线索 / 2 客户 / 3 商机（crm_routes 口径）；线索无记忆键作用域，跳过。"""
    atype = {2: "customer", 3: "project"}.get(int(activity_type or 0))
    if not atype or not activity_type_id:
        return []
    return [{"type": atype, "id": str(activity_type_id)}]


async def add_activity_extract_event(session: AsyncSession, *, tenant_id: int, user_id: int,
                                     content: str, activity_type: int, activity_type_id: int,
                                     membership_id: int | None = None) -> bool:
    """跟进/拜访记录写入时（同一事务）落抽取事件。"""
    return await add_extract_event(session, tenant_id=tenant_id, user_id=user_id, text=content,
                                   anchors=activity_anchors(activity_type, activity_type_id),
                                   source="activity", membership_id=membership_id)


__all__ = ["activity_anchors", "add_activity_extract_event", "add_extract_event", "emit_chat_extract_event"]
