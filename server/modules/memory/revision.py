"""EV3 记忆修订链（从 service.py 拆出，W3.4 棘轮口径）：乐观锁 + CAS + 修订历史。

对标 harness `fleet.py:639-709`——`memory_before_sha256` 校验、单次 replace、全程哈希留痕。
协议语义见 AI_MEMORY_DESIGN §6 与方案文档 EV3 节。
"""
from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from infra.log import get_logger
from infra.snowflake import new_id
from .models import AgentMemory, AiMemoryRevision

log = get_logger("memory")


async def record_revision(session: AsyncSession, *, tenant_id: int, memory_id: int, kind: str,
                          before_value_hash: str | None, after_value_hash: str | None,
                          run_id: int | None = None, author_agent: str | None = None,
                          summary: str | None = None) -> None:
    """修订链 append-only 写入（seq 同记忆内单调）；失败不阻断主流程（链断可由审计补证）。"""
    try:
        seq = int((await session.execute(text(
            "SELECT coalesce(max(seq), 0) FROM ai_memory_revision WHERE tenant_id = :t AND memory_id = :m"),
            {"t": tenant_id, "m": memory_id})).scalar() or 0) + 1
        session.add(AiMemoryRevision(
            id=new_id(), tenant_id=tenant_id, memory_id=memory_id, seq=seq, kind=kind,
            before_value_hash=before_value_hash, after_value_hash=after_value_hash,
            diff_summary=(summary or "")[:400] or None,
            source_run_id=run_id, author_agent=author_agent, actor_type=2,
            gmt_create_time=datetime.now(UTC)))
    except Exception as exc:  # noqa: BLE001 —— 修订链写失败不回滚业务写入（与审计钩子分离）
        await log.awarning("memory revision record failed", memory_id=str(memory_id), error=str(exc))


async def attach_before_hashes(session: AsyncSession, *, tenant_id: int, candidates: list[dict],
                               anchor_refs: list[dict], owner_mid: int | None = None,
                               scope_types: dict | None = None) -> list[dict]:
    """EV3：为候选注入 `before_value_sha256`（抽取时该锚点+键现行 active 值的哈希）。

    只读哈希不读正文——不违反「抽取输入不含历史记忆原文」（防复读回路）；哈希是并发控制
    元数据。commit 侧据它做乐观锁：现行值已变 → stale_revision 拒绝（宁可重抽不可错覆）。
    """
    st = scope_types or {"customer": 1, "project": 2, "contact": 3, "user": 4, "tenant": 5}
    rows = (await session.execute(text(
        "SELECT mem_key, anchor_refs, value_hash, scope_type, owner_mid FROM agent_memory "
        "WHERE tenant_id = :t AND status = 1"), {"t": tenant_id})).mappings().all()
    for cand in candidates:
        key = str(cand.get("mem_key") or "").strip()
        cand_anchors = [a for a in (cand.get("anchor_refs") or anchor_refs) if isinstance(a, dict)]
        current: set[str] = set()
        for r in rows:
            if r["mem_key"] != key:
                continue
            refs = r["anchor_refs"] or []
            if not refs:
                continue
            same_anchor = any(
                str(a.get("type", "")) in st and st[str(a.get("type"))] == int(r["scope_type"])
                and str(a.get("id")) in {str(x.get("id")) for x in refs}
                for a in cand_anchors)
            if not same_anchor:
                continue
            if int(r["scope_type"]) == 4 and owner_mid is not None and int(r["owner_mid"] or 0) != int(owner_mid):
                continue
            current.add(r["value_hash"])
        if current:
            cand["before_value_sha256"] = "|".join(sorted(current))
    return candidates


def check_before_hash(cand_before: str | None, current_hashes: set[str]) -> bool:
    """EV3 乐观锁纯判定（可单测）：候选未见值哈希 ⊆ 现行被覆盖值集合才允许覆盖。

    - 候选未携带（旧调用方兼容）→ 放行，行级 CAS 仍兜底；
    - 携带但抽取时所见值已不在现行集合 → 抽取到 commit 之间值已被并发修改 → 拒绝。
    """
    if not cand_before:
        return True
    seen = {h for h in cand_before.split("|") if h}
    return bool(seen & current_hashes)


async def cas_supersede(session: AsyncSession, *, tenant_id: int, old_rows: list[AgentMemory],
                        new_row_id: int, new_value_hash: str, run_id: int | None,
                        author_agent: str | None, old_trusts: list[int] | None = None,
                        new_trust: int | None = None) -> bool:
    """EV3 CAS 取代：旧行必须仍处于「生效 + 值未变」才允许取代。

    SAVEPOINT 内原子执行（UPDATE + 行数校验 + 修订链写入）；行数不足 = 并发已改 →
    本候选整体放弃，部分改动随 savepoint 回滚，防「双 active」丢失更新。返回是否成功。
    """
    ok = False
    try:
        async with session.begin_nested():
            cas = await session.execute(text(
                "UPDATE agent_memory SET status = 2, superseded_by = :nid, gmt_modify_time = now() "
                "WHERE tenant_id = :t AND id = ANY(:ids) AND status = 1 AND value_hash = ANY(:hs)"),
                {"nid": new_row_id, "t": tenant_id, "ids": [int(e.id) for e in old_rows],
                 "hs": [e.value_hash for e in old_rows]})
            ok = int(cas.rowcount or 0) == len(old_rows)
            if ok:
                for e in old_rows:
                    await record_revision(session, tenant_id=tenant_id, memory_id=int(e.id),
                                          kind="supersede", before_value_hash=e.value_hash,
                                          after_value_hash=new_value_hash, run_id=run_id,
                                          author_agent=author_agent,
                                          summary=f"被新值取代（trust {int(e.trust_level)}→{new_trust if new_trust is not None else '?'}）")
    except SQLAlchemyError:  # savepoint 回滚即 CAS 失败（并发已改），候选整体放弃——不吞非 DB 异常
        ok = False
    return ok


__all__ = ["attach_before_hashes", "cas_supersede", "check_before_hash", "record_revision"]
