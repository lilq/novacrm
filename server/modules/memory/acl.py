"""记忆权限物化（P1-2；TECH §2〔T29/T34〕/ TOOLS §4.4 / MEMORY §7.2）。

`obj_principals` 是**预过滤**列，不是判定依据（判定仍在读路径逐锚点实时复核）。这里按当前
授权语义物化：
- 对象有负责人 → `p:o:<owner_mid>`（负责人本人）
- 对象无负责人 → `p:t:<tenant>`（读路径对无负责人对象不设 owner 限制）
- 数据范围 ≥ 本部门/全租户的角色 → `p:r:<role_code>`（这些角色的成员可读租户内对象）
- user scope → `p:m:<membership_id>`（仅本人；RLS 再兜一层）

不写 `p:x`：`p:x` 是租户内公开，会让预过滤退化为全员可见；也不写 `p:t` 给有负责人的对象，
否则同样的原因。`acl_epoch` 是租户级单调纪元：权限事件触发器 +1，读路径对落后纪元的行回退
实时复核，重算作业再把预过滤列追平。
"""
from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from modules.crm.models import CrmContact, CrmCustomer, CrmOpportunity
from modules.identity.models import SysRole

from .models import AgentMemory

SCOPE_USER = 4


async def tenant_epoch(session: AsyncSession, tenant_id: int) -> int:
    # sys_tenant 本身无 tenant_id 列、不受 RLS 约束；纪元按租户主键读取
    return int((await session.execute(text(
        "SELECT acl_epoch FROM sys_tenant WHERE id = :t"), {"t": tenant_id})).scalar_one_or_none() or 0)


async def _owner_user_id(session: AsyncSession, tenant_id: int, anchor: dict) -> int | None:
    atype, aid = str(anchor.get("type") or ""), str(anchor.get("id") or "")
    if not aid.isdigit():
        return None
    if atype == "customer":
        return (await session.execute(select(CrmCustomer.owner_user_id).where(
            CrmCustomer.id == int(aid), CrmCustomer.tenant_id == tenant_id,
            CrmCustomer.deleted_at.is_(None)))).scalar_one_or_none()
    if atype == "project":
        return (await session.execute(select(CrmOpportunity.owner_user_id).where(
            CrmOpportunity.id == int(aid), CrmOpportunity.tenant_id == tenant_id,
            CrmOpportunity.deleted_at.is_(None)))).scalar_one_or_none()
    if atype == "contact":
        return (await session.execute(select(CrmCustomer.owner_user_id).join(
            CrmContact, CrmContact.customer_id == CrmCustomer.id).where(
            CrmContact.id == int(aid), CrmContact.tenant_id == tenant_id, CrmContact.deleted_at.is_(None),
            CrmCustomer.deleted_at.is_(None)))).scalar_one_or_none()
    return None


async def _membership_id(session: AsyncSession, tenant_id: int, user_id: int | None) -> int | None:
    if user_id is None:
        return None
    return (await session.execute(text(
        "SELECT id FROM sys_membership WHERE tenant_id = :t AND user_id = :u AND deleted_at IS NULL"),
        {"t": tenant_id, "u": int(user_id)})).scalar_one_or_none()


async def _wide_role_tokens(session: AsyncSession, tenant_id: int) -> set[str]:
    """数据范围 ≥ 本部门（2）/全租户（3）的角色：其成员可读租户内他人负责的对象。"""
    rows = (await session.execute(select(SysRole.code).where(
        SysRole.tenant_id == tenant_id, SysRole.data_scope >= 2, SysRole.deleted_at.is_(None)))).scalars().all()
    return {f"p:r:{code}" for code in rows}


async def principals_for_anchors(session: AsyncSession, tenant_id: int, anchors: list[dict]) -> list[str]:
    parts: set[str] = set(await _wide_role_tokens(session, tenant_id))
    for anchor in anchors:
        owner_uid = await _owner_user_id(session, tenant_id, anchor)
        if owner_uid is None:
            # 读路径对无负责人对象不做 owner 限制（visible_anchors 的当前语义）→ 预过滤必须放行租户
            parts.add(f"p:t:{tenant_id}")
            continue
        owner_mid = await _membership_id(session, tenant_id, owner_uid)
        if owner_mid is None:
            parts.add(f"p:t:{tenant_id}")
        else:
            parts.add(f"p:o:{int(owner_mid)}")
    return sorted(parts)


async def principals_for_memory(session: AsyncSession, tenant_id: int, scope_type: int,
                                anchors: list[dict], owner_mid: int | None) -> list[str]:
    if int(scope_type) == SCOPE_USER:
        return [f"p:m:{int(owner_mid)}"] if owner_mid else []
    return await principals_for_anchors(session, tenant_id, anchors)


async def recompute_memory_acl(session: AsyncSession, tenant_id: int, limit: int = 500) -> int:
    """把落后纪元的记忆行重算 principals 并追平 epoch（分批；作业调用）。"""
    epoch = await tenant_epoch(session, tenant_id)
    if epoch <= 0:
        return 0
    rows = (await session.execute(select(AgentMemory).where(
        AgentMemory.tenant_id == tenant_id, AgentMemory.status.in_((0, 1)),
        AgentMemory.acl_epoch < epoch).limit(limit))).scalars().all()
    for row in rows:
        row.obj_principals = await principals_for_memory(
            session, tenant_id, int(row.scope_type), row.anchor_refs or [], row.owner_mid)
        row.acl_epoch = epoch
        session.add(row)
    await session.flush()
    return len(rows)


__all__ = ["principals_for_anchors", "principals_for_memory", "recompute_memory_acl", "tenant_epoch"]
