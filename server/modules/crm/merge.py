"""客户合并（I7；P10；PRD §5.2「合并工具」）。

同一租户内把重复客户档案合并：来源客户的联系人/商机/合同/拜访/协作者/跟进/任务全部改挂到保留客户，
来源客户软删进回收站（逻辑删两态，TECH〔T1〕），合并留痕进审计与保留客户的时间线。
仅租户管理员可操作；跨租户不存在合并（客户不做跨租户唯一性判断，PRD §5.2 规则 2）。
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id
from modules.identity.models import SysAuditLog
from modules.identity.service import PrincipalContext
from .models import CrmActivity, CrmContact, CrmContract, CrmCustomer, CrmCustomerCollaborator, CrmOpportunity, CrmVisit

COPY_IF_EMPTY = ("region", "address", "website", "email", "telephone", "enterprise_category",
                 "enterprise_nature", "social_credit_code")


class MergeError(Exception):
    def __init__(self, msg: str, code: str = "MERGE.INVALID") -> None:
        super().__init__(msg)
        self.code = code


async def _load(session: AsyncSession, tenant_id: int, customer_id: int, what: str) -> CrmCustomer:
    row = (await session.execute(select(CrmCustomer).where(
        CrmCustomer.id == customer_id, CrmCustomer.tenant_id == tenant_id,
        CrmCustomer.deleted_at.is_(None)))).scalar_one_or_none()
    if row is None:
        raise MergeError(f"{what}客户不存在", "MERGE.NOT_FOUND")
    return row


async def _counts(session: AsyncSession, tenant_id: int, cid: int) -> dict:
    async def one(stmt):
        return int((await session.execute(stmt)).scalar_one() or 0)
    return {
        "contacts": await one(select(func.count()).select_from(CrmContact).where(
            CrmContact.tenant_id == tenant_id, CrmContact.customer_id == cid, CrmContact.deleted_at.is_(None))),
        "opportunities": await one(select(func.count()).select_from(CrmOpportunity).where(
            CrmOpportunity.tenant_id == tenant_id, CrmOpportunity.customer_id == cid, CrmOpportunity.deleted_at.is_(None))),
        "contracts": await one(select(func.count()).select_from(CrmContract).where(
            CrmContract.tenant_id == tenant_id, CrmContract.customer_id == cid, CrmContract.deleted_at.is_(None))),
        "visits": await one(select(func.count()).select_from(CrmVisit).where(
            CrmVisit.tenant_id == tenant_id, CrmVisit.customer_id == cid, CrmVisit.deleted_at.is_(None))),
        "activities": await one(select(func.count()).select_from(CrmActivity).where(
            CrmActivity.tenant_id == tenant_id, CrmActivity.activity_type == 2,
            CrmActivity.activity_type_id == cid, CrmActivity.deleted_at.is_(None))),
    }


async def preview(session: AsyncSession, p: PrincipalContext, source_id: int, target_id: int) -> dict:
    """合并预览：双方档案差异 + 将被改挂的关联对象数量。"""
    src = await _load(session, p.tenant_id, source_id, "来源")
    tgt = await _load(session, p.tenant_id, target_id, "保留")
    if src.id == tgt.id:
        raise MergeError("来源客户与保留客户不能是同一个", "MERGE.SAME")
    fields = []
    for f in ("customer_name", "customer_code", "social_credit_code", "region", "address", "website",
              "email", "telephone", "enterprise_category", "enterprise_nature", "owner_user_id"):
        a, b = getattr(src, f, None), getattr(tgt, f, None)
        if a != b:
            fields.append({"field": f, "source": a, "target": b,
                           "action": "保留" if b not in (None, "") else ("以来源补齐" if a not in (None, "") else "不变")})
    return {"source": {"id": str(src.id), "name": src.customer_name, "code": src.customer_code,
                       "mobile_mask": src.mobile_mask, "created_at": src.gmt_create_time},
            "target": {"id": str(tgt.id), "name": tgt.customer_name, "code": tgt.customer_code,
                       "mobile_mask": tgt.mobile_mask, "created_at": tgt.gmt_create_time},
            "diff": fields, "moving": await _counts(session, p.tenant_id, src.id),
            "staying": await _counts(session, p.tenant_id, tgt.id)}


async def merge(session: AsyncSession, p: PrincipalContext, source_id: int, target_id: int) -> dict:
    """执行合并（仅租户管理员；PRD §5.2 规则 6 删除客户仅管理员，合并同样使来源档案退出）。"""
    if p.data_scope != 3 and "tenant_admin" not in p.roles:
        raise MergeError("仅租户管理员可合并客户", "MERGE.PERM_DENIED")
    info = await preview(session, p, source_id, target_id)
    tid, src, tgt = p.tenant_id, source_id, target_id
    moved = await _counts(session, tid, src)
    await session.execute(text("UPDATE crm_contact SET customer_id = :t WHERE tenant_id = :tid AND customer_id = :s"),
                          {"t": tgt, "tid": tid, "s": src})
    await session.execute(text("UPDATE crm_opportunity SET customer_id = :t WHERE tenant_id = :tid AND customer_id = :s"),
                          {"t": tgt, "tid": tid, "s": src})
    await session.execute(text("UPDATE crm_contract SET customer_id = :t WHERE tenant_id = :tid AND customer_id = :s"),
                          {"t": tgt, "tid": tid, "s": src})
    await session.execute(text("UPDATE crm_visit SET customer_id = :t WHERE tenant_id = :tid AND customer_id = :s"),
                          {"t": tgt, "tid": tid, "s": src})
    await session.execute(text("UPDATE crm_activity SET activity_type_id = :t WHERE tenant_id = :tid "
                               "AND activity_type = 2 AND activity_type_id = :s"), {"t": tgt, "tid": tid, "s": src})
    # 任务关联是 JSON {obj_type: 2, obj_id: "<id>"}：按值匹配改挂（id 以字符串承载——雪花 ID bigint 契约）
    await session.execute(text(
        # CAST 而非 ::：psycopg 命名参数后跟 :: 会被误解析为类型转换（ADR-032）
        "UPDATE crm_task SET related = json_build_object('obj_type', 2, 'obj_id', CAST(:t AS text)) "
        "WHERE tenant_id = :tid AND related->>'obj_type' = '2' AND related->>'obj_id' = CAST(:s AS text)"),
        {"t": str(tgt), "tid": tid, "s": str(src)})
    # 协作者：来源侧有、保留侧没有的成员迁过去（不产生重复行）
    await session.execute(text(
        "UPDATE crm_customer_collaborator SET customer_id = :t WHERE tenant_id = :tid AND customer_id = :s "
        "AND deleted_at IS NULL AND NOT EXISTS (SELECT 1 FROM crm_customer_collaborator c WHERE c.tenant_id = :tid "
        "AND c.customer_id = :t AND c.user_id = crm_customer_collaborator.user_id AND c.deleted_at IS NULL)"),
        {"t": tgt, "tid": tid, "s": src})
    src_row, tgt_row = await _load(session, tid, src, "来源"), await _load(session, tid, tgt, "保留")
    filled = []
    for f in COPY_IF_EMPTY:
        if getattr(tgt_row, f, None) in (None, "") and getattr(src_row, f, None) not in (None, ""):
            if f == "social_credit_code" and src_row.social_credit_code:
                dup = (await session.execute(select(CrmCustomer.id).where(
                    CrmCustomer.tenant_id == tid, CrmCustomer.social_credit_code == src_row.social_credit_code,
                    CrmCustomer.id.notin_([src, tgt]), CrmCustomer.deleted_at.is_(None)))).scalar_one_or_none()
                if dup is not None:
                    continue  # 统一社会信用代码已被第三个客户占用：不迁，留给人工处理
            setattr(tgt_row, f, getattr(src_row, f))
            filled.append(f)
    if tgt_row.primary_contact_id is None:
        pc = (await session.execute(select(CrmContact.id).where(
            CrmContact.tenant_id == tid, CrmContact.customer_id == tgt, CrmContact.deleted_at.is_(None))
            .order_by(CrmContact.is_primary.desc(), CrmContact.id).limit(1))).scalar_one_or_none()
        if pc is not None:
            tgt_row.primary_contact_id = pc
    if src_row.last_time and (not tgt_row.last_time or src_row.last_time > tgt_row.last_time):
        tgt_row.last_time, tgt_row.last_content = src_row.last_time, src_row.last_content
    ext = dict(src_row.ext or {})
    ext["merged_into"] = str(tgt)
    ext["merged_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    src_row.ext, src_row.deleted_at, src_row.archive_state = ext, datetime.now(UTC), 1
    src_row.modifier_id, src_row.modifier_name = p.user_id, p.realname
    tgt_row.modifier_id, tgt_row.modifier_name = p.user_id, p.realname
    session.add_all([src_row, tgt_row])
    actor = (p.user_id, p.realname or f"成员{p.user_id}")
    session.add(CrmActivity(id=new_id(), tenant_id=tid, activity_type=2, activity_type_id=tgt,
                            category="merge", creator_id=actor[0], creator_name=actor[1],
                            related_ids={"merged_customer_id": str(src)},
                            content=f"合并客户「{src_row.customer_name}」：带入商机 {moved['opportunities']} 个、"
                                    f"联系人 {moved['contacts']} 个、合同 {moved['contracts']} 份、拜访 {moved['visits']} 次"))
    session.add(SysAuditLog(id=new_id(), tenant_id=tid, category="CRM", actor_type=1, actor_id=actor[0],
                            actor_name=actor[1], action="customer.merge", target_type="crm_customer",
                            target_id=str(tgt), before={"source": str(src)},
                            after={"moving": moved, "filled_fields": filled}))
    await session.flush()
    return {"target_id": str(tgt), "source_id": str(src), "moved": moved, "filled_fields": filled,
            "preview": info}
