"""CC20 投标分册草稿工作区装配（api 组装层）。

- 起草：AI 分册草稿 + 一条 AgentRun（run 级隔离），草稿只进 `workspace/{tenant}/{run}/`；
- 审定保存（status=1）：按分册前缀取最新草稿，提升到正式工件命名空间（复制 + 审计）。
- 失败降级：工作区/审计失败不阻断起草或保存主流程（草稿仍在工作区，可人工重试）。
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id


async def stash_draft(session: AsyncSession, *, tenant_id: int, request_id: int,
                      section_type: int, content: str, skill_version: str = "unknown",
                      endpoint_id: str | None = None, degraded: bool = False,
                      tokens_in: int | None = None, tokens_out: int | None = None,
                      user_id: int = 0, realname: str = "") -> dict | None:
    """把 AI 分册草稿写入 run 级工作区；返回指针（含 run_id）；失败返回 None。"""
    try:
        from ai.ledger import AgentRun
        from infra.otel import new_trace_id
        from infra.workspace import bid_draft_name, put_draft

        run_id = new_id()
        session.add(AgentRun(
            id=run_id, tenant_id=tenant_id, agent_id="a5_bid",
            skill="bid.draft_section", skill_version=skill_version,
            trace_id=new_trace_id(), trigger="web_ui", queue_class="interactive",
            status=1, turns=1, tokens_in=tokens_in, tokens_out=tokens_out,
            endpoint_id=endpoint_id, degraded=degraded,
            creator_id=user_id, creator_name=realname or f"成员{user_id}"))
        await session.flush()
        pointer = await put_draft(tenant_id=tenant_id, run_id=int(run_id),
                                  name=bid_draft_name(request_id, section_type),
                                  content=content.encode("utf-8"))
        await session.commit()
        return {**pointer, "run_id": str(run_id)}
    except Exception:  # noqa: BLE001 —— 工作区是隔离面，失败不阻断起草返回
        await session.rollback()
        return None


async def promote_on_approve(session: AsyncSession, *, tenant_id: int, request_id: int,
                             section_type: int, version: int, user_id: int,
                             realname: str = "") -> dict | None:
    """审定保存时把该分册最新工作区草稿提升到正式命名空间；失败返回 None。"""
    try:
        from infra.audit_chain import audit_write
        from infra.workspace import bid_draft_prefix, latest_draft, list_tenant_drafts, promote

        prefix = bid_draft_prefix(request_id, section_type)
        latest = latest_draft(await list_tenant_drafts(tenant_id, limit=100), prefix=prefix)
        if latest is None:
            return None
        promoted = await promote(
            tenant_id=tenant_id, run_id=int(latest["run_id"]),
            storage_key=str(latest.get("storage_key") or ""),
            name=f"{prefix}-v{int(version)}.md", target_purpose="bid_section",
            approver=realname or str(user_id))
        await audit_write(
            session, tenant_id, category="AI", action="bid.section.workspace_promote",
            actor_id=user_id, actor_name=realname or str(user_id),
            target_type="bid_request", target_id=str(request_id),
            after={"name": promoted["name"], "section_type": section_type,
                   "version": int(version), "promoted_from": promoted["promoted_from"]})
        return promoted
    except Exception:  # noqa: BLE001 —— 提升失败不回滚已保存分册（草稿仍在工作区）
        return None


__all__ = ["stash_draft", "promote_on_approve"]
