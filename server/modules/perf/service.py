"""目标绩效服务（I7；PRD §5.6〔R25〕〔R26〕；TECH §4.6〔T7〕）。

- 目标 = 周期 × 维度 × 对象（集团/子公司/事业部/部门/个人），parent_target_id 构成分解链
- 分解约束统一为「下级合计 ≥ 上级」（允许层层加码，不允许分解后总额低于上级）：提交分解时校验并提示差额
- 达成统计：合同额 ← 生效合同；回款额 ← 已核销回款；立项数 ← 期内新增商机；全部按数据权限过滤
- 目标审核 / 绩效计划走统一审批引擎（biz_type=target_review / perf_plan）
- 集团目标维护在集团账户，由集团管理人员在管辖范围内分解到子公司：子公司租户内落镜像目标（只读），
  子公司在其下继续分解；镜像落库经 SECURITY DEFINER 函数 fn_group_target_dispatch（跨租户写）
- 归属口径 v1：个人 = 商机负责人；部门/事业部 = 商机负责人所在部门（物化路径前缀，含下级）；
  子公司 = 全租户。合同与回款经关联合同的商机归属。
"""
from __future__ import annotations

import io
import re
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import bindparam, func, or_, select, text, true
from sqlalchemy import bindparam as _bp
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id
from modules.crm.models import CrmActivity, CrmContract, CrmLead, CrmOpportunity, CrmReceivables, CrmReceivablesPlan
from modules.identity.models import SysAuditLog, SysDept, SysMembership, SysTenant, SysUser
from modules.identity.service import PrincipalContext

from .models import PerfAssessment, PerfAssessmentItem, PerfTarget

DIMENSIONS = {1: "合同额", 2: "回款额", 3: "新增立项数"}
OWNER_TYPES = {1: "集团", 2: "子公司", 3: "事业部", 4: "部门", 5: "个人"}
TARGET_STATUS = {0: "草稿", 1: "审批中", 2: "生效", 3: "已驳回"}
ASSESS_STATUS = {0: "待自评", 1: "自评完成", 2: "经理已评", 3: "已归档"}
EXPORT_MAX_ROWS = 200  # SECURITY §5.2：export.max_rows = 200
_PERIOD = re.compile(r"^(\d{4})(?:-(Q[1-4])|-(0[1-9]|1[0-2]))?$")


class PerfError(Exception):
    def __init__(self, msg: str, code: str = "PERF.INVALID", extra: dict | None = None) -> None:
        super().__init__(msg)
        self.code, self.extra = code, extra or {}


def period_range(period: str) -> tuple[date, date]:
    """周期 → [起, 止) 日期区间；格式非法即拒（防把任意字符串带进统计口径）。"""
    m = _PERIOD.match((period or "").strip())
    if not m:
        raise PerfError("周期格式须为 YYYY / YYYY-Qn / YYYY-MM", "PERF.INVALID")
    y = int(m.group(1))
    if m.group(2):
        sm = (int(m.group(2)[1]) - 1) * 3 + 1
        start, end = date(y, sm, 1), (date(y, sm + 3, 1) if sm + 3 <= 12 else date(y + 1, sm - 9, 1))
    elif m.group(3):
        mo = int(m.group(3))
        start, end = date(y, mo, 1), (date(y, mo + 1, 1) if mo < 12 else date(y + 1, 1, 1))
    else:
        start, end = date(y, 1, 1), date(y + 1, 1, 1)
    return start, end


def can_manage(p: PrincipalContext) -> bool:
    """目标分解/考核评定：租户管理员、销售经理（数据范围 ≠ 本人）。

    集团账户上下文下管理权来自**集团角色**而非业务租户的数据范围——集团成员在集团租户内只持最小内置角色
    （数据范围 = 本人），若只看 data_scope 会把集团管理人员误判为无权制定集团目标（E2E 实测）。"""
    if p.is_group and "group_manager" in p.group_roles:
        return True
    return p.data_scope != 1


def _scope_cond(p: PrincipalContext):
    """数据权限 → 商机负责人过滤条件（PRD §3.3：本人 / 本部门及以下 / 全租户）。"""
    if p.data_scope == 1:
        return CrmOpportunity.owner_user_id == p.user_id
    if p.data_scope == 2 and p.dept_path not in ("", "/"):
        return CrmOpportunity.owner_user_id.in_(select(SysMembership.user_id).where(
            SysMembership.tenant_id == CrmOpportunity.tenant_id, SysMembership.deleted_at.is_(None),
            SysMembership.dept_id.in_(select(SysDept.id).where(
                or_(SysDept.path == p.dept_path, SysDept.path.like(p.dept_path + "/%"))))))
    return true()


def _owner_cond(owner_type: int, owner_id: int):
    """目标对象 → 实际值归属条件（合同/回款经关联合同的商机归属）。"""
    if owner_type == 5:
        return CrmOpportunity.owner_user_id == owner_id
    if owner_type in (3, 4):
        # 部门/事业部：商机负责人所在部门 = 目标部门或其下级（物化路径前缀，按段匹配）
        dept_path = select(SysDept.path).where(SysDept.id == owner_id).scalar_subquery()
        return CrmOpportunity.owner_user_id.in_(
            select(SysMembership.user_id)
            .join(SysDept, SysDept.id == SysMembership.dept_id)
            .where(SysMembership.tenant_id == CrmOpportunity.tenant_id,
                   SysMembership.deleted_at.is_(None),
                   or_(SysDept.id == owner_id, SysDept.path.like(func.concat(dept_path, "/%")))))
    return true()  # 子公司（集团）= 全租户


async def actual_value(session: AsyncSession, tenant_id: int, period: str, dimension: int,
                       owner_type: int, owner_id: int) -> Decimal:
    """某目标对象的实际值（按 PRD §5.6 规则 2 的取数口径）。"""
    start, end = period_range(period)
    own = _owner_cond(owner_type, owner_id)
    if dimension == 1:
        q = (select(func.coalesce(func.sum(CrmContract.money), 0))
             .join(CrmOpportunity, CrmOpportunity.id == CrmContract.opp_id)
             .where(CrmContract.tenant_id == tenant_id, CrmContract.deleted_at.is_(None),
                    CrmContract.lifecycle_status.in_((1, 2, 3)), CrmContract.check_status == 2,
                    CrmContract.sign_date >= start, CrmContract.sign_date < end, own))
    elif dimension == 2:
        at = func.coalesce(CrmReceivables.return_time, CrmReceivables.gmt_create_time)
        q = (select(func.coalesce(func.sum(CrmReceivables.money), 0))
             .join(CrmContract, CrmContract.id == CrmReceivables.contract_id)
             .join(CrmOpportunity, CrmOpportunity.id == CrmContract.opp_id)
             .where(CrmReceivables.tenant_id == tenant_id, CrmReceivables.deleted_at.is_(None),
                    CrmReceivables.check_status == 2, at >= start, at < end, own))
    else:
        q = (select(func.count()).select_from(CrmOpportunity)
             .where(CrmOpportunity.tenant_id == tenant_id, CrmOpportunity.deleted_at.is_(None),
                    CrmOpportunity.gmt_create_time >= start, CrmOpportunity.gmt_create_time < end, own))
    return Decimal((await session.execute(q)).scalar_one() or 0)


def _audit(session: AsyncSession, p: PrincipalContext, action: str, target_id, after: dict) -> None:
    session.add(SysAuditLog(id=new_id(), tenant_id=p.tenant_id, category="PERF", actor_type=1,
                            actor_id=p.user_id, actor_name=p.realname or f"成员{p.user_id}", action=action,
                            target_type="perf_target", target_id=str(target_id), after=after))


async def get_target(session: AsyncSession, tenant_id: int, target_id: int) -> PerfTarget:
    row = (await session.execute(select(PerfTarget).where(
        PerfTarget.id == target_id, PerfTarget.tenant_id == tenant_id,
        PerfTarget.deleted_at.is_(None)))).scalar_one_or_none()
    if row is None:
        raise PerfError("目标不存在", "PERF.NOT_FOUND")
    return row


async def create_target(session: AsyncSession, p: PrincipalContext, *, owner_type: int, owner_id: int,
                        period: str, dimension: int, amount, parent_target_id: int | None = None,
                        note: str | None = None, target_tenant_id: int | None = None) -> PerfTarget:
    """制定目标（草稿）。销售代表只能给自己定个人目标（R：本人目标）；其余须管理员/经理。"""
    period_range(period)
    if dimension not in DIMENSIONS or owner_type not in OWNER_TYPES:
        raise PerfError("维度或对象类型非法", "PERF.INVALID")
    try:
        amount_dec = Decimal(str(amount)).quantize(Decimal("0.01"))
    except Exception as exc:
        raise PerfError("目标值须为数字", "PERF.INVALID") from exc
    if amount_dec <= 0:
        raise PerfError("目标值必须大于 0", "PERF.INVALID")
    if not can_manage(p) and not (owner_type == 5 and owner_id == p.user_id):
        raise PerfError("仅管理员/经理可制定目标（销售代表仅可制定本人目标）", "PERF.PERM_DENIED")
    if parent_target_id is not None:
        parent = await get_target(session, p.tenant_id, parent_target_id)
        if (parent.period, parent.dimension) != (period, dimension):
            raise PerfError("下级目标的周期与维度须与上级一致", "PERF.INVALID")
        if parent.status == 3:
            raise PerfError("上级目标已被驳回", "PERF.INVALID")
    row = PerfTarget(id=new_id(), tenant_id=p.tenant_id, owner_type=owner_type, owner_id=int(owner_id),
                     target_tenant_id=target_tenant_id, period=period.strip(), dimension=dimension,
                     amount=amount_dec, parent_target_id=parent_target_id, status=0,
                     note=(note or "")[:500] or None, creator_id=p.user_id,
                     creator_name=p.realname or f"成员{p.user_id}")
    session.add(row)
    await session.flush()
    _audit(session, p, "target.create", row.id, {"period": period, "dimension": dimension,
                                                 "owner_type": owner_type, "owner_id": str(owner_id),
                                                 "amount": str(amount_dec)})
    return row


async def update_target(session: AsyncSession, p: PrincipalContext, target_id: int, amount, note=None) -> PerfTarget:
    """调整目标值（仅草稿/已驳回可改；生效目标不可改——须新版本走审批）。"""
    if not can_manage(p):
        raise PerfError("仅管理员/经理可调整目标", "PERF.PERM_DENIED")
    row = await get_target(session, p.tenant_id, target_id)
    if row.status not in (0, 3) or row.target_tenant_id is not None:
        raise PerfError("仅草稿/已驳回的本租户目标可调整（集团下发的镜像目标只读）", "PERF.READONLY")
    try:
        row.amount = Decimal(str(amount)).quantize(Decimal("0.01"))
    except Exception as exc:
        raise PerfError("目标值须为数字", "PERF.INVALID") from exc
    if row.amount <= 0:
        raise PerfError("目标值必须大于 0", "PERF.INVALID")
    if note is not None:
        row.note = note[:500] or None
    row.status, row.modifier_id, row.modifier_name = 0, p.user_id, p.realname
    _audit(session, p, "target.update", row.id, {"amount": str(row.amount)})
    return row


async def delete_target(session: AsyncSession, p: PrincipalContext, target_id: int) -> None:
    if not can_manage(p):
        raise PerfError("仅管理员/经理可删除目标", "PERF.PERM_DENIED")
    row = await get_target(session, p.tenant_id, target_id)
    child = (await session.execute(select(PerfTarget.id).where(
        PerfTarget.parent_target_id == row.id, PerfTarget.deleted_at.is_(None)).limit(1))).scalar_one_or_none()
    if child is not None:
        raise PerfError("已有下级分解的目标须先删除其下级", "PERF.HAS_CHILDREN")
    if row.target_tenant_id is not None:
        raise PerfError("集团下发的镜像目标只读", "PERF.READONLY")
    row.deleted_at = datetime.now(UTC)
    _audit(session, p, "target.delete", row.id, {"amount": str(row.amount)})


async def children_sum(session: AsyncSession, parent_id: int) -> tuple[Decimal, int]:
    """已分解的下级合计（草稿/审批中/生效都计入）。"""
    rows = (await session.execute(select(PerfTarget.amount).where(
        PerfTarget.parent_target_id == parent_id, PerfTarget.status.in_((0, 1, 2)),
        PerfTarget.deleted_at.is_(None)))).scalars().all()
    return sum((Decimal(r) for r in rows), Decimal(0)), len(rows)


async def submit_target(session: AsyncSession, p: PrincipalContext, target_id: int) -> dict:
    """提交目标审核（统一审批引擎 biz_type=target_review）。

    下发前硬校验〔R25〕：已有下级分解的，下级合计不得低于上级——不足即拒并提示差额。"""
    row = await get_target(session, p.tenant_id, target_id)
    if not can_manage(p) and not (row.owner_type == 5 and row.owner_id == p.user_id):
        raise PerfError("无权提交该目标的审核（仅本人目标或管理员/经理）", "PERF.PERM_DENIED")
    if row.status != 0:
        raise PerfError(f"仅草稿目标可提交（当前 {TARGET_STATUS.get(row.status)}）", "PERF.STATE")
    total, n = await children_sum(session, row.id)
    if n and total < row.amount:
        raise PerfError(f"下级目标合计 {total} 低于上级 {row.amount}（差额 {row.amount - total}）——"
                        "下级合计须 ≥ 上级", "PERF.SUM_TOO_SMALL",
                        {"children_sum": str(total), "parent": str(row.amount),
                         "gap": str(row.amount - total)})
    from modules.approval.service import submit_approval

    actor = (p.user_id, p.realname or f"成员{p.user_id}")
    inst = await submit_approval(session, tenant_id=p.tenant_id, biz_type="target_review",
                                 biz_id=row.id, submitter=actor)
    row.status = 1
    row.approval_instance_id = int(inst["instance_id"])
    _audit(session, p, "target.submit", row.id, {"approval_instance_id": inst["instance_id"],
                                                 "children_sum": str(total)})
    return {"target_id": str(row.id), "status": row.status, "approval_instance_id": inst["instance_id"]}


async def approval_done(session: AsyncSession, tenant_id: int, target_id: int, approved: bool) -> None:
    """审批回调：通过 → 生效；拒绝 → 驳回（可修改后重新提交）。"""
    row = await get_target(session, tenant_id, target_id)
    row.status = 2 if approved else 3
    session.add(SysAuditLog(id=new_id(), tenant_id=tenant_id, category="PERF", actor_type=4, actor_id=0,
                            actor_name="system", action="target.approval_done", target_type="perf_target",
                            target_id=str(row.id), after={"approved": approved, "status": row.status}))


async def _owner_names(session: AsyncSession, rows: list[PerfTarget]) -> dict[tuple[int, int], str]:
    users = {r.owner_id for r in rows if r.owner_type == 5}
    depts = {r.owner_id for r in rows if r.owner_type in (3, 4)}
    # owner_type 1 = 集团（owner_id 即集团账户租户）：此前未解析，集团层目标在树里显示成「对象{id}」（界面实测发现）
    tenants = ({r.target_tenant_id for r in rows if r.target_tenant_id} | {r.owner_id for r in rows if r.owner_type == 2}
               | {r.owner_id for r in rows if r.owner_type == 1})
    names: dict[tuple[int, int], str] = {}
    if users:
        for uid, name in (await session.execute(select(SysUser.id, SysUser.realname).where(SysUser.id.in_(users)))).all():
            names[(5, uid)] = name or f"成员{uid}"
    if depts:
        for did, name in (await session.execute(select(SysDept.id, SysDept.name).where(SysDept.id.in_(depts)))).all():
            names[(4, did)] = names[(3, did)] = name
    if tenants:
        for tid, name in (await session.execute(select(SysTenant.id, SysTenant.name).where(SysTenant.id.in_(tenants)))).all():
            names[(2, tid)] = names[(1, tid)] = name
    return names


def _visible(p: PrincipalContext, row: PerfTarget) -> bool:
    """数据范围裁剪：业务租户内 scope=1 只看本人目标及其上级链（由 tree 统一放行祖先）。

    集团账户上下文：可见性由集团数据权限决定（路由层已校验 group_manager，且集团账户管理员无数据权限），
    集团层/子公司层目标不属于任何个人，不能按业务租户的 data_scope 过滤（E2E 实测：集团层节点被滤空）。"""
    if p.is_group:
        return True
    return p.data_scope != 1 or (row.owner_type == 5 and row.owner_id == p.user_id)


async def target_tree(session: AsyncSession, p: PrincipalContext, period: str) -> list[dict]:
    """目标树（P23）+ 达成（P24）：每个节点的下级合计、实际值、达成率与差额。"""
    period_range(period)
    rows = (await session.execute(select(PerfTarget).where(
        PerfTarget.tenant_id == p.tenant_id, PerfTarget.period == period.strip(),
        PerfTarget.deleted_at.is_(None)).order_by(PerfTarget.id))).scalars().all()
    by_id = {r.id: r for r in rows}
    visible_ids = {r.id for r in rows if _visible(p, r)}
    for r in rows:  # 本人目标的上级链对其可见（否则看不到自己那一档挂在哪）
        cur = r
        while cur.parent_target_id in by_id and r.id in visible_ids:
            visible_ids.add(cur.parent_target_id)
            cur = by_id[cur.parent_target_id]
    names = await _owner_names(session, rows)
    # 实际值：业务租户内按归属口径取数；集团账户内只对「下发给子公司」的子目标跨租户聚合，
    # 集团层节点 = 其下各级之和（从叶子向上汇总）
    actual_of: dict[int, Decimal] = {}
    if p.is_group:
        for r in rows:
            if r.target_tenant_id is not None:
                actual_of[r.id] = await group_actual(session, p.tenant_id, [r.target_tenant_id], period, r.dimension)
        for r in reversed(rows):  # rows 按 id 升序 → 后代在前
            if r.id in actual_of and r.parent_target_id in by_id:
                actual_of[r.parent_target_id] = actual_of.get(r.parent_target_id, Decimal(0)) + actual_of[r.id]
    else:
        for r in rows:
            if r.id in visible_ids:
                actual_of[r.id] = await actual_value(session, p.tenant_id, period, r.dimension,
                                                     r.owner_type, r.owner_id)
    out = []
    for r in rows:
        if r.id not in visible_ids:
            continue
        total, n = await children_sum(session, r.id)
        actual = actual_of.get(r.id, Decimal(0))
        out.append({
            "id": str(r.id), "parent_target_id": str(r.parent_target_id) if r.parent_target_id else None,
            "owner_type": r.owner_type, "owner_type_label": OWNER_TYPES.get(r.owner_type, str(r.owner_type)),
            "owner_id": str(r.owner_id), "owner_name": names.get((r.owner_type, r.owner_id), f"对象{r.owner_id}"),
            "target_tenant_id": str(r.target_tenant_id) if r.target_tenant_id else None,
            "readonly": r.target_tenant_id is not None or not can_manage(p),
            "period": r.period, "dimension": r.dimension, "dimension_label": DIMENSIONS.get(r.dimension),
            "amount": str(r.amount), "status": r.status, "status_label": TARGET_STATUS.get(r.status, str(r.status)),
            "children_sum": str(total), "children_count": n, "actual": str(actual),
            "achievement_rate": round(float(actual / r.amount) * 100, 1) if r.amount else None,
            "gap": str(r.amount - actual), "note": r.note,
            "approval_instance_id": str(r.approval_instance_id) if r.approval_instance_id else None,
        })
    return out


# ── 集团目标（P59） ───────────────────────────────────────────────────────

async def group_actual(session: AsyncSession, group_id: int, tenant_ids: list[int], period: str,
                       dimension: int) -> Decimal:
    """集团口径实际值：经集团安全视图按管辖范围跨租户聚合（只读聚合，不下钻业务明细）。"""
    from modules.group.service import run_group_reader

    start, end = period_range(period)
    params = {"ids": tenant_ids, "s": start.isoformat(), "e": end.isoformat()}

    # 绑定参数后一律写 CAST(:x AS date)：psycopg 把「:参数::类型」误解析为类型转换（ADR-032）
    if dimension == 1:
        sql = ("SELECT coalesce(sum(money), 0)::float8 AS v FROM v_group_contract "
               "WHERE tenant_id IN :ids AND lifecycle_status IN (1, 2, 3) AND check_status = 2 "
               "AND sign_date >= CAST(:s AS date) AND sign_date < CAST(:e AS date)")
    elif dimension == 2:
        sql = ("SELECT coalesce(sum(money), 0)::float8 AS v FROM v_group_receivable "
               "WHERE tenant_id IN :ids AND check_status = 2 AND return_time IS NOT NULL "
               "AND return_time >= CAST(:s AS date) AND return_time < CAST(:e AS date)")
    else:
        sql = ("SELECT count(*)::float8 AS v FROM v_group_opportunity "
               "WHERE tenant_id IN :ids AND created_at >= CAST(:s AS date) AND created_at < CAST(:e AS date)")
    stmt = text(sql).bindparams(_bp("ids", expanding=True))
    rows = await run_group_reader(group_id, tenant_ids, stmt, params)
    return Decimal(str(rows[0]["v"])) if rows else Decimal(0)


async def dispatch(session: AsyncSession, p: PrincipalContext, parent_id: int, items: list[dict]) -> dict:
    """集团目标分解到子公司：集团侧落子目标 + 子公司租户落镜像（经 SECURITY DEFINER 函数）。

    - 仅集团管理人员（管辖范围内）；- 下发前硬校验 Σ下级 ≥ 上级（已有下级 + 本次下发合计）。"""
    from modules.group import service as group

    if not group.is_group_manager(p):
        raise PerfError("仅集团管理人员可分解集团目标", "PERF.PERM_DENIED")
    parent = await get_target(session, p.tenant_id, parent_id)
    if parent.status not in (0, 2):
        raise PerfError("上级目标不在可分解状态", "PERF.STATE")
    subs = set(await group.subsidiary_ids(session, p.tenant_id))
    if not items or len(items) > 200:
        raise PerfError("单次下发 1–200 个子公司目标", "PERF.INVALID")
    plan: list[tuple[int, Decimal]] = []
    total_new = Decimal(0)
    for it in items:
        tid = int(it.get("target_tenant_id") or 0)
        if tid not in subs or tid not in set(p.managed_tenant_ids):
            raise PerfError(f"子公司 {tid} 不在本集团或不在你的管辖范围内", "PERF.OUT_OF_SCOPE")
        try:
            amt = Decimal(str(it.get("amount"))).quantize(Decimal("0.01"))
        except Exception as exc:
            raise PerfError("目标值须为数字", "PERF.INVALID") from exc
        if amt <= 0:
            raise PerfError("目标值必须大于 0", "PERF.INVALID")
        plan.append((tid, amt))
        total_new += amt
    existed, n_old = await children_sum(session, parent.id)
    if existed + total_new < parent.amount:
        raise PerfError(f"下级目标合计 {existed + total_new} 低于集团目标 {parent.amount}"
                        f"（差额 {parent.amount - existed - total_new}）——下级合计须 ≥ 上级",
                        "PERF.SUM_TOO_SMALL", {"children_sum": str(existed + total_new),
                                               "parent": str(parent.amount),
                                               "gap": str(parent.amount - existed - total_new)})
    actor = (p.user_id, p.realname or f"成员{p.user_id}")
    child_ids, mirror_ids = [], []
    for tid, amt in plan:
        cid = new_id()
        session.add(PerfTarget(id=cid, tenant_id=p.tenant_id, owner_type=2, owner_id=tid,
                               target_tenant_id=tid, period=parent.period,
                               dimension=parent.dimension, amount=amt, parent_target_id=parent.id,
                               status=2, creator_id=actor[0], creator_name=actor[1]))
        child_ids.append(cid)
        mirror_ids.append(new_id())
    await session.flush()
    try:
        n = (await session.execute(text(
            "SELECT fn_group_target_dispatch(:targets, :parents, :mirrors, :dims, :periods, :amounts, "
            ":actor_membership, :actor_name)"),
            {"targets": [t for t, _a in plan], "parents": child_ids,
             "mirrors": mirror_ids, "dims": [parent.dimension] * len(plan),
             "periods": [parent.period] * len(plan), "amounts": [a for _t, a in plan],
             "actor_membership": p.membership_id, "actor_name": actor[1]})).scalar_one()
    except Exception as exc:
        raise _fn_error(exc) from exc
    _audit(session, p, "group.target.dispatch", parent.id,
           {"children": [str(c) for c in child_ids], "tenants": [str(t) for t, _a in plan],
            "sum": str(existed + total_new)})
    return {"parent_id": str(parent.id), "dispatched": int(n), "children_ids": [str(c) for c in child_ids],
            "children_sum": str(existed + total_new)}


def _fn_error(exc: Exception) -> PerfError:
    text_ = str(exc)
    for code, msg in (("TARGET.OUT_OF_SCOPE", "目标子公司不在你的管辖范围内"),
                      ("TARGET.NOT_GROUP_MANAGER", "仅集团管理人员可分解集团目标"),
                      ("GROUP.ACTOR_MISMATCH", "执行人校验失败（请重新登录后重试）")):
        if code in text_:
            return PerfError(msg, code)
    return PerfError("集团目标下发失败（数据库函数拒绝）", "PERF.FN_FAILED")


# ── 考核表（P25） ─────────────────────────────────────────────────────────

async def create_assessment(session: AsyncSession, p: PrincipalContext, period: str, user_id: int,
                            items: list[dict]) -> PerfAssessment:
    """经理为本部门成员建考核表（指标项 + 权重；权重合计须 = 100）。"""
    if not can_manage(p):
        raise PerfError("仅管理员/经理可制定考核表", "PERF.PERM_DENIED")
    period_range(period)
    if not 1 <= len(items) <= 20:
        raise PerfError("考核指标项 1–20 条", "PERF.INVALID")
    weights = []
    for it in items:
        try:
            w = Decimal(str(it.get("weight"))).quantize(Decimal("0.01"))
        except Exception as exc:
            raise PerfError("权重须为数字", "PERF.INVALID") from exc
        if w <= 0 or not (it.get("name") or "").strip():
            raise PerfError("指标项须有名称且权重大于 0", "PERF.INVALID")
        weights.append(w)
    if sum(weights) != Decimal("100"):
        raise PerfError(f"权重合计须等于 100（当前 {sum(weights)}）", "PERF.WEIGHT")
    ms_q = select(SysMembership).where(
        SysMembership.tenant_id == p.tenant_id, SysMembership.user_id == user_id,
        SysMembership.deleted_at.is_(None), SysMembership.status == 1)
    ms = (await session.execute(ms_q)).scalars().first()
    if ms is None:
        raise PerfError("被考核人不是本租户在职成员", "PERF.INVALID")
    dup_q = select(PerfAssessment.id).where(
        PerfAssessment.tenant_id == p.tenant_id, PerfAssessment.period == period.strip(),
        PerfAssessment.user_id == user_id, PerfAssessment.deleted_at.is_(None))
    if (await session.execute(dup_q)).scalar_one_or_none() is not None:
        raise PerfError("该成员本周期已有考核表", "PERF.DUPLICATE")
    aid = new_id()
    actor_name = p.realname or f"成员{p.user_id}"
    row = PerfAssessment(id=aid, tenant_id=p.tenant_id, period=period.strip(), user_id=user_id,
                         dept_id=ms.dept_id, status=0, manager_id=p.user_id, creator_id=p.user_id,
                         creator_name=actor_name)
    session.add(row)
    for i, (it, w) in enumerate(zip(items, weights)):
        session.add(PerfAssessmentItem(id=new_id(), tenant_id=p.tenant_id, assessment_id=aid,
                                       name=it["name"].strip()[:128], weight=w, order_num=i,
                                       creator_id=p.user_id, creator_name=actor_name))
    await session.flush()
    session.add(SysAuditLog(id=new_id(), tenant_id=p.tenant_id, category="PERF", actor_type=1,
                            actor_id=p.user_id, actor_name=actor_name, action="assessment.create",
                            target_type="perf_assessment", target_id=str(aid),
                            after={"period": row.period, "user_id": str(user_id), "items": len(items)}))
    return row


async def _assessment(session: AsyncSession, p: PrincipalContext, assessment_id: int) -> PerfAssessment:
    row = (await session.execute(select(PerfAssessment).where(
        PerfAssessment.id == assessment_id, PerfAssessment.tenant_id == p.tenant_id,
        PerfAssessment.deleted_at.is_(None)))).scalar_one_or_none()
    if row is None:
        raise PerfError("考核表不存在", "PERF.NOT_FOUND")
    return row


def _weighted(scores: dict[int, Decimal], items: list[PerfAssessmentItem], field: str) -> Decimal:
    return sum((Decimal(i.weight) / 100 * scores[i.id] for i in items), Decimal(0)).quantize(Decimal("0.01"))


async def _score(session: AsyncSession, p: PrincipalContext, assessment_id: int, scores: dict, *,
                 self_eval: bool) -> PerfAssessment:
    row = await _assessment(session, p, assessment_id)
    if self_eval:
        if row.user_id != p.user_id:
            raise PerfError("只能填写本人的自评", "PERF.PERM_DENIED")
        if row.status != 0:
            raise PerfError("考核表当前不可自评", "PERF.STATE")
    else:
        if not can_manage(p):
            raise PerfError("仅管理员/经理可评分", "PERF.PERM_DENIED")
        if row.status not in (0, 1):
            raise PerfError("考核表当前不可评分", "PERF.STATE")
    items = (await session.execute(select(PerfAssessmentItem).where(
        PerfAssessmentItem.assessment_id == row.id, PerfAssessmentItem.deleted_at.is_(None))
        .order_by(PerfAssessmentItem.order_num))).scalars().all()
    by_id = {i.id: i for i in items}
    if set(scores) != set(by_id):
        raise PerfError("须对全部指标项打分", "PERF.INCOMPLETE")
    parsed: dict[int, Decimal] = {}
    for iid, val in scores.items():
        try:
            sc = Decimal(str(val)).quantize(Decimal("0.01"))
        except Exception as exc:
            raise PerfError("分数须为数字", "PERF.INVALID") from exc
        if not 0 <= sc <= 100:
            raise PerfError("分数范围 0–100", "PERF.INVALID")
        parsed[iid] = sc
    for i in items:
        setattr(i, "self_score" if self_eval else "manager_score", parsed[i.id])
        i.modifier_id, i.modifier_name = p.user_id, p.realname
    total = _weighted(parsed, items, "self_score")
    if self_eval:
        row.self_total, row.status = total, 1
    else:
        row.manager_total, row.status, row.manager_id = total, 2, p.user_id
    session.add(SysAuditLog(id=new_id(), tenant_id=p.tenant_id, category="PERF", actor_type=1,
                            actor_id=p.user_id, actor_name=p.realname or f"成员{p.user_id}",
                            action="assessment.self" if self_eval else "assessment.score",
                            target_type="perf_assessment", target_id=str(row.id),
                            after={"total": str(total), "status": row.status}))
    return row


async def self_score(session: AsyncSession, p: PrincipalContext, assessment_id: int, scores: dict) -> PerfAssessment:
    return await _score(session, p, assessment_id, scores, self_eval=True)


async def manager_score(session: AsyncSession, p: PrincipalContext, assessment_id: int, scores: dict,
                        comment: str | None = None) -> PerfAssessment:
    row = await _score(session, p, assessment_id, scores, self_eval=False)
    if comment is not None:
        row.comment = comment[:1000] or None
    return row


async def archive_assessment(session: AsyncSession, p: PrincipalContext, assessment_id: int) -> PerfAssessment:
    """考核结果留档（归档后只读）。"""
    if not can_manage(p):
        raise PerfError("仅管理员/经理可归档考核表", "PERF.PERM_DENIED")
    row = await _assessment(session, p, assessment_id)
    if row.status != 2:
        raise PerfError("须经理评分完成后方可归档", "PERF.STATE")
    row.status = 3
    session.add(SysAuditLog(id=new_id(), tenant_id=p.tenant_id, category="PERF", actor_type=1,
                            actor_id=p.user_id, actor_name=p.realname or f"成员{p.user_id}",
                            action="assessment.archive", target_type="perf_assessment",
                            target_id=str(row.id), after={"manager_total": str(row.manager_total)}))
    return row


async def list_assessments(session: AsyncSession, p: PrincipalContext, period: str | None) -> list[dict]:
    conds = [PerfAssessment.tenant_id == p.tenant_id, PerfAssessment.deleted_at.is_(None)]
    if period:
        period_range(period)
        conds.append(PerfAssessment.period == period.strip())
    if p.data_scope == 1:
        conds.append(PerfAssessment.user_id == p.user_id)  # 销售代表：本人目标 / 自评
    rows = (await session.execute(select(PerfAssessment).where(*conds)
                                  .order_by(PerfAssessment.id.desc()).limit(500))).scalars().all()
    users = {r.user_id for r in rows} | {r.manager_id for r in rows if r.manager_id}
    names = dict((await session.execute(
        select(SysUser.id, SysUser.realname).where(SysUser.id.in_(users)))).all()) if users else {}
    return [{"id": str(r.id), "period": r.period, "user_id": str(r.user_id),
             "user_name": names.get(r.user_id) or f"成员{r.user_id}",
             "manager_name": names.get(r.manager_id) if r.manager_id else None,
             "self_total": str(r.self_total) if r.self_total is not None else None,
             "manager_total": str(r.manager_total) if r.manager_total is not None else None,
             "status": r.status, "status_label": ASSESS_STATUS.get(r.status, str(r.status)),
             "comment": r.comment, "can_self": r.user_id == p.user_id and r.status == 0,
             "can_score": can_manage(p) and r.status in (0, 1), "can_archive": can_manage(p) and r.status == 2,
             "time": r.gmt_create_time} for r in rows]


async def assessment_detail(session: AsyncSession, p: PrincipalContext, assessment_id: int) -> dict:
    row = await _assessment(session, p, assessment_id)
    if p.data_scope == 1 and row.user_id != p.user_id:
        raise PerfError("考核表不存在", "PERF.NOT_FOUND")
    items = (await session.execute(select(PerfAssessmentItem).where(
        PerfAssessmentItem.assessment_id == row.id, PerfAssessmentItem.deleted_at.is_(None))
        .order_by(PerfAssessmentItem.order_num))).scalars().all()
    head = (await list_assessments(session, p, None))
    meta = next((x for x in head if x["id"] == str(row.id)), {})
    return {**meta, "items": [{"id": str(i.id), "name": i.name, "weight": str(i.weight),
                               "self_score": str(i.self_score) if i.self_score is not None else None,
                               "manager_score": str(i.manager_score) if i.manager_score is not None else None,
                               "note": i.note} for i in items]}


# ── 内置报表（P35） ───────────────────────────────────────────────────────

REPORT_KEYS = ("funnel", "conversion", "ranking", "lead_source", "activity", "receivables")


def _month_range(period: str | None, months: int = 6) -> tuple[date, date]:
    """跟进量报表的区间：给了周期用周期；否则取最近 N 个月（含当月）的整月区间。"""
    if period:
        return period_range(period)
    today = date.today()
    y, m = today.year, today.month
    for _ in range(months - 1):
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    start = date(y, m, 1)
    ey, em = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return start, date(ey, em, 1)


async def report(session: AsyncSession, p: PrincipalContext, key: str, *, period: str | None = None) -> dict:
    """内置报表（确定性 SQL，按数据权限过滤；PRD §5.8）。目标达成见 /targets/tree。"""
    tid = p.tenant_id
    scope = _scope_cond(p)
    data: list[dict] = []
    summary: dict | None = None
    if key == "funnel":
        rows = (await session.execute(select(CrmOpportunity.stage_code, func.count(),
                                             func.coalesce(func.sum(CrmOpportunity.estimate_amount), 0))
                                     .where(CrmOpportunity.tenant_id == tid, CrmOpportunity.deleted_at.is_(None), scope)
                                     .group_by(CrmOpportunity.stage_code))).all()
        data = [{"stage_code": s, "stage": STAGE_LABELS.get(s, s), "count": int(n), "amount": str(a)} for s, n, a in rows]
        cols = [("stage", "阶段"), ("count", "商机数"), ("amount", "金额合计")]
        summary = {"total": sum(d["count"] for d in data), "amount": str(sum(Decimal(d["amount"]) for d in data))}
    elif key == "conversion":
        rows = (await session.execute(select(CrmOpportunity.stage_code, func.count())
                                     .where(CrmOpportunity.tenant_id == tid, CrmOpportunity.deleted_at.is_(None), scope)
                                     .group_by(CrmOpportunity.stage_code))).all()
        cnt = {s: int(n) for s, n in rows}
        total, won = sum(cnt.values()), cnt.get("won", 0)
        closed = won + cnt.get("lost", 0)
        data = [{"stage": STAGE_LABELS.get(s, s), "count": n, "share": round(n / total * 100, 1) if total else None}
                for s, n in rows]
        cols = [("stage", "阶段"), ("count", "商机数"), ("share", "占比 %")]
        summary = {"total": total, "won": won, "win_rate_of_closed": round(won / closed * 100, 1) if closed else None}
    elif key == "ranking":
        rows = (await session.execute(select(CrmOpportunity.owner_user_id, func.count(),
                                             func.count().filter(CrmOpportunity.end_type == 1),
                                             func.coalesce(func.sum(CrmOpportunity.estimate_amount)
                                                           .filter(CrmOpportunity.end_type == 1), 0))
                                     .where(CrmOpportunity.tenant_id == tid, CrmOpportunity.deleted_at.is_(None), scope,
                                            CrmOpportunity.owner_user_id.is_not(None))
                                     .group_by(CrmOpportunity.owner_user_id).order_by(func.count().desc()).limit(100))).all()
        users = dict((await session.execute(
            select(SysUser.id, SysUser.realname).where(SysUser.id.in_([r[0] for r in rows])))).all()) if rows else {}
        data = [{"owner": users.get(u) or f"成员{u}", "total": int(n), "won": int(w), "won_amount": str(a)} for u, n, w, a in rows]
        cols = [("owner", "负责人"), ("total", "商机数"), ("won", "中标数"), ("won_amount", "中标金额")]
        summary = {"won": sum(d["won"] for d in data), "won_amount": str(sum(Decimal(d["won_amount"]) for d in data))}
    elif key == "lead_source":
        rows = (await session.execute(select(CrmLead.source_type, func.count(),
                                             func.count().filter(CrmLead.project_id.is_not(None)))
                                     .where(CrmLead.tenant_id == tid, CrmLead.deleted_at.is_(None))
                                     .group_by(CrmLead.source_type))).all()
        data = [{"source_type": s, "count": int(n), "established": int(e),
                 "rate": round(e / n * 100, 1) if n else None} for s, n, e in rows]
        cols = [("source_type", "来源类型"), ("count", "线索数"), ("established", "已立项"), ("rate", "立项率 %")]
    elif key == "activity":
        start, end = _month_range(period)
        mine = CrmActivity.creator_id == p.user_id if p.data_scope == 1 else true()
        # 分组键复用同一个表达式对象：SELECT 与 GROUP BY 各写一遍 to_char(…, :param) 会被 PG 判为不同表达式
        month = func.to_char(CrmActivity.gmt_create_time, "YYYY-MM")
        rows = (await session.execute(select(month.label("month"), func.count())
                                     .where(CrmActivity.tenant_id == tid, CrmActivity.deleted_at.is_(None), mine,
                                            CrmActivity.gmt_create_time >= start, CrmActivity.gmt_create_time < end)
                                     .group_by(month).order_by(month))).all()
        data = [{"month": m, "count": int(n)} for m, n in rows]
        cols = [("month", "月份"), ("count", "跟进量")]
        summary = {"from": start.isoformat(), "to": end.isoformat(), "total": sum(d["count"] for d in data)}
    elif key == "receivables":
        plan_sum = func.coalesce(func.sum(CrmReceivablesPlan.money), 0)
        got_sum = func.coalesce(func.sum(CrmReceivables.money).filter(CrmReceivables.check_status == 2), 0)
        rows = (await session.execute(
            select(CrmContract.id, CrmContract.name, plan_sum, got_sum)
            .join(CrmOpportunity, CrmOpportunity.id == CrmContract.opp_id)
            .join(CrmReceivablesPlan, CrmReceivablesPlan.contract_id == CrmContract.id, isouter=True)
            .join(CrmReceivables, CrmReceivables.contract_id == CrmContract.id, isouter=True)
            .where(CrmContract.tenant_id == tid, CrmContract.deleted_at.is_(None), scope)
            .group_by(CrmContract.id, CrmContract.name)
            .order_by(plan_sum.desc()).limit(EXPORT_MAX_ROWS))).all()
        data = [{"contract": name, "planned": str(pl), "received": str(rc), "outstanding": str(pl - rc)} for _i, name, pl, rc in rows]
        cols = [("contract", "合同"), ("planned", "计划回款"), ("received", "已回款"), ("outstanding", "待回款")]
    else:
        raise PerfError("未知的报表", "PERF.INVALID")
    session.add(SysAuditLog(id=new_id(), tenant_id=tid, category="REPORT", actor_type=1, actor_id=p.user_id,
                            actor_name=p.realname or f"成员{p.user_id}", action="report.view",
                            target_type="report", target_id=key, after={"rows": len(data), "period": period}))
    return {"key": key, "columns": cols, "rows": data[:EXPORT_MAX_ROWS],
            "truncated": len(data) > EXPORT_MAX_ROWS, "summary": summary, "time": datetime.now(UTC)}


STAGE_LABELS = {"valid": "有效项目", "bidding": "投标中", "opened": "已开标", "won": "中标", "lost": "失标", "closed": "合同签订"}


_SENSITIVE_EXPORT_KEYS = (
    "mobile", "phone", "tel", "email", "id_card", "id_no", "cert_no", "social_credit",
)


def mask_export_value(key: str, value):
    """导出模板默认掩码（AI_SECURITY §5.3：L3+ 字段默认走掩码，显式选择明文须带理由留痕）。

    报表当前不含手机号/证件号列；此函数是导出组件的统一兜底——后续新增联系人/客户列时，
    不掩码即泄露，不能依赖每个报表作者记得处理。
    """
    if value is None:
        return value
    k = (key or "").lower()
    if not any(token in k for token in _SENSITIVE_EXPORT_KEYS):
        return value
    text = str(value)
    if "email" in k and "@" in text:
        local, _, domain = text.partition("@")
        return (local[:1] + "***") + "@" + domain
    if "mobile" in k or "phone" in k or "tel" in k:
        from infra.security import mask_mobile

        return mask_mobile(text)
    # 证件/社会信用代码：保留前 4 后 4
    return text[:4] + "****" + text[-4:] if len(text) > 8 else "****"


def export_xlsx(key: str, columns: list[tuple[str, str]], rows: list[dict]) -> bytes:
    """导出 Excel（openpyxl；行数 ≤ export.max_rows）。敏感列默认掩码。"""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = key[:31]
    ws.append([label for _k, label in columns])
    for r in rows[:EXPORT_MAX_ROWS]:
        ws.append([mask_export_value(k, r.get(k)) for k, _label in columns])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
