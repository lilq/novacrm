"""集团域服务（I7；TECH §8 跨租户三通道；PRD §3.1/§3.3/§5.3；OPS §2.2）。

跨租户只有三条通道，其余一律隔离：
1. 集团视图（只读聚合 / 子公司只读浏览）：owner-definer 安全视图 + novacrm_group_reader（只授视图）；
   `app.tenant_ids` 只由服务端计算 = 管辖范围 ∩ 集团关系，任何请求参数都不能扩大它；逐次审计。
   集团账户管理员「配置权与数据权分离」——不因 group_admin 身份获得集团视图数据权限（〔R8〕）。
2. 跨租户审批：随 I7 批 4 接入审批流 group_approval 节点。
3. 集团查重 / 撞单：SECURITY DEFINER 函数（fn_group_dedup / fn_collision_create / fn_collision_decide /
   fn_collision_projection）——函数内校验角色与管辖范围后切换 app.tenant_id 读写，双侧审计；
   不使用 BYPASSRLS，不放宽 tenant_isolation。

撞单败诉方口径：现行阶段模板的终态「closed」已定案为「合同签订」（ADR-031），PRD〔R21〕的独立「关闭」
终态没有单独实现——败诉方按「失标 + 输单原因=competitor + 备注撞单裁决」由系统驱动置位
（豁免顺序约束与报告归档闸，〔R76〕），时间线记「系统驱动·跳阶段」。口径冲突已在 ADR-041 登记。
"""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import TextClause, delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import bind_tenant, get_engine
from infra.log import get_logger
from infra.snowflake import new_id
from modules.identity.models import (SysAuditLog, SysDept, SysMembership, SysMembershipRole, SysRole,
                                     SysTenant, SysUser)
from modules.identity.service import PrincipalContext, hash_password, seed_builtin_roles
from .models import CollisionRequest, GroupInvite, SysGroupMemberScope, SysGroupRole, SysTenantRelation

log = get_logger("group")

GROUP_ROLES = {"group_admin": "集团账户管理员", "group_manager": "集团管理人员", "group_approver": "集团审批人"}
INVITE_TTL_H = 72
COLLISION_STATUS = {0: "待仲裁", 1: "归申请方", 2: "归原跟进方", 3: "允许并存", 4: "已撤回"}
STAGE_LABELS = {"valid": "有效项目", "bidding": "投标中", "opened": "已开标", "won": "中标", "lost": "失标", "closed": "合同签订"}


class GroupError(Exception):
    def __init__(self, msg: str, code: str = "GROUP.INVALID") -> None:
        super().__init__(msg)
        self.code = code


def normalize_project(name: str | None) -> str:
    """查重归一（与 fn_group_dedup / fn_collision_create 中的 SQL 正则保持同一口径）。"""
    return re.sub(r"[\s\W　]+", "", (name or "").lower())


def is_group_admin(p: PrincipalContext) -> bool:
    return bool(p.is_group) and "group_admin" in p.group_roles


def is_group_manager(p: PrincipalContext) -> bool:
    return bool(p.is_group) and ("group_manager" in p.group_roles or "group_approver" in p.group_roles)


def data_tenants(p: PrincipalContext) -> list[int]:
    """集团视图可见的子公司集合：集团管理/审批人员 = 其管辖范围；集团账户管理员默认无数据权限（〔R8〕）。"""
    if not p.is_group or not is_group_manager(p):
        return []
    return sorted(p.managed_tenant_ids)


def sla_due(now: datetime | None, urgent: bool) -> datetime:
    """仲裁 SLA（PRD〔R23〕）：默认 2 个工作日；距招标截止 ≤5 天为紧急，缩短为 1 个工作日。"""
    cur = (now or datetime.now(UTC)).replace(tzinfo=UTC)
    left = 1 if urgent else 2
    while left:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            left -= 1
    return cur


# ── 开通 / 加入 ───────────────────────────────────────────────────────────

async def open_group(session: AsyncSession, p: PrincipalContext, name: str) -> tuple[SysTenant, SysMembership]:
    """开通集团账户（OPS §2.2 第 1 步）：type=2 租户 + 发起人成为集团成员并任 group_admin。

    发起人在集团租户内同时持 tenant_admin 角色——仅用于沿用既有「租户管理员」管理端点（加成员等），
    集团能力一律以 sys_group_role 判定。平台运营后台（P65）批量开通随 I8。"""
    name = (name or "").strip()
    if not 2 <= len(name) <= 64:
        raise GroupError("集团名称 2–64 字", "GROUP.INVALID")
    gid = new_id()
    actor = (p.user_id, p.realname or f"成员{p.user_id}")
    tenant = SysTenant(id=gid, name=name, type=2, status=1, creator_id=actor[0], creator_name=actor[1])
    session.add(tenant)
    await session.flush()
    # 后续写入的行都属于新集团租户：先把会话绑定过去（WITH CHECK 才会放行）
    await bind_tenant(session, gid, **{"app.user_id": p.user_id, "app.membership_id": 0})
    ms = SysMembership(id=new_id(), tenant_id=gid, user_id=p.user_id, status=1, joined_at=datetime.now(UTC),
                       creator_id=actor[0], creator_name=actor[1])
    session.add(ms)
    await session.flush()
    await seed_builtin_roles(session, gid)
    role = (await session.execute(select(SysRole).where(SysRole.tenant_id == gid, SysRole.code == "tenant_admin"))).scalar_one()
    session.add(SysMembershipRole(id=new_id(), tenant_id=gid, membership_id=ms.id, role_id=role.id,
                                  creator_id=actor[0], creator_name=actor[1]))
    session.add(SysGroupRole(id=new_id(), group_tenant_id=gid, membership_id=ms.id, role_code="group_admin",
                             creator_id=actor[0], creator_name=actor[1]))
    dept = SysDept(id=new_id(), tenant_id=gid, parent_id=None, name="集团", path="/", creator_id=actor[0], creator_name=actor[1])
    session.add(dept)
    await session.flush()
    dept.path = f"/{dept.id}"
    session.add(_audit(gid, p, "group.open", gid, {"name": name}))
    return tenant, ms


async def create_invite(session: AsyncSession, p: PrincipalContext, ttl_h: int = INVITE_TTL_H) -> str:
    """生成一次性邀请码：明文只在此处返回一次，库里只存 sha256。"""
    code = "G-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(10))
    session.add(GroupInvite(id=new_id(), group_tenant_id=p.tenant_id,
                            code_hash=hashlib.sha256(code.encode()).hexdigest(),
                            expires_at=datetime.now(UTC) + timedelta(hours=min(max(ttl_h, 1), 168)),
                            creator_id=p.user_id, creator_name=p.realname))
    session.add(_audit(p.tenant_id, p, "group.invite.create", p.tenant_id, {}))
    return code


async def join_group(session: AsyncSession, p: PrincipalContext, code: str) -> int:
    """子公司加入集团：经 SECURITY DEFINER 函数校验（本租户管理员 + 邀请码有效 + 未入其他集团）。"""
    try:
        await session.execute(
            text("SELECT fn_group_join(:code, :actor_id, :actor_name, :rel, :audit)"),
            {"code": (code or "").strip().upper(), "actor_id": p.user_id,
             "actor_name": p.realname or f"成员{p.user_id}", "rel": new_id(), "audit": new_id()})
    except Exception as exc:
        raise _fn_error(exc) from exc
    row = (await session.execute(select(SysTenantRelation.group_tenant_id).where(
        SysTenantRelation.biz_tenant_id == p.tenant_id))).scalar_one_or_none()
    return int(row or 0)


async def my_group(session: AsyncSession, p: PrincipalContext) -> dict | None:
    """子公司视角的本集团信息（只读自己那一行关系）。"""
    row = (await session.execute(
        select(SysTenantRelation.group_tenant_id, SysTenant.name).join(
            SysTenant, SysTenant.id == SysTenantRelation.group_tenant_id)
        .where(SysTenantRelation.biz_tenant_id == p.tenant_id))).first()
    return {"group_tenant_id": str(row[0]), "group_name": row[1]} if row else None


# ── 成员 / 角色 / 管辖范围（集团账户管理员） ────────────────────────────────

async def add_group_member(session: AsyncSession, p: PrincipalContext, email: str, realname: str,
                           password: str | None, role_codes: list[str]) -> dict:
    user = (await session.execute(select(SysUser).where(SysUser.email == email))).scalar_one_or_none()
    if user is None:
        if not password or not any(ch.isdigit() for ch in password) or not any(ch.isalpha() for ch in password):
            raise GroupError("新成员须提供含字母数字的初始密码", "GROUP.WEAK_PASSWORD")
        user = SysUser(id=new_id(), email=email, password_hash=hash_password(password), realname=realname,
                       creator_id=p.user_id, creator_name=p.realname)
        session.add(user)
        await session.flush()
    dup = (await session.execute(select(SysMembership).where(
        SysMembership.user_id == user.id, SysMembership.tenant_id == p.tenant_id,
        SysMembership.deleted_at.is_(None)))).scalar_one_or_none()
    if dup is not None:
        raise GroupError("该用户已是本集团成员", "GROUP.DUPLICATE")
    ms = SysMembership(id=new_id(), tenant_id=p.tenant_id, user_id=user.id, status=1, joined_at=datetime.now(UTC),
                       creator_id=p.user_id, creator_name=p.realname)
    session.add(ms)
    await session.flush()
    # 集团租户内给一个最小内置角色：无业务数据，仅使 membership 可被既有端点识别
    role = (await session.execute(select(SysRole).where(
        SysRole.tenant_id == p.tenant_id, SysRole.code == "sales_rep", SysRole.deleted_at.is_(None)))).scalar_one_or_none()
    if role is not None:
        session.add(SysMembershipRole(id=new_id(), tenant_id=p.tenant_id, membership_id=ms.id, role_id=role.id,
                                      creator_id=p.user_id, creator_name=p.realname))
    for code in role_codes:
        _check_role(code)
        session.add(SysGroupRole(id=new_id(), group_tenant_id=p.tenant_id, membership_id=ms.id, role_code=code,
                                 creator_id=p.user_id, creator_name=p.realname))
    session.add(_audit(p.tenant_id, p, "group.member.add", ms.id, {"email": email, "roles": role_codes}))
    return {"membership_id": str(ms.id), "user_id": str(user.id), "realname": realname}


def _check_role(code: str) -> None:
    if code not in GROUP_ROLES:
        raise GroupError(f"非法集团角色：{code}（{list(GROUP_ROLES)}）", "GROUP.INVALID")


async def set_member_role(session: AsyncSession, p: PrincipalContext, membership_id: int,
                         role_codes: list[str]) -> SysMembership:
    """覆盖式设置集团角色；返回目标成员（调用方据此让其主体缓存即时失效）。"""
    for code in role_codes:
        _check_role(code)
    target = await _group_membership(session, p, membership_id)
    if target.user_id == p.user_id and "group_admin" not in role_codes:
        raise GroupError("不能移除自己的集团账户管理员角色（须先指派另一位管理员）", "GROUP.SELF_DEMOTE")
    # 覆盖式更新用即时批量 DELETE：ORM 的 session.delete 要到 flush 才生效，且单元工作先 INSERT 后 DELETE，
    # 会撞 uq_group_role 唯一约束
    await session.execute(delete(SysGroupRole).where(
        SysGroupRole.group_tenant_id == p.tenant_id, SysGroupRole.membership_id == membership_id))
    for code in set(role_codes):
        session.add(SysGroupRole(id=new_id(), group_tenant_id=p.tenant_id, membership_id=membership_id,
                                 role_code=code, creator_id=p.user_id, creator_name=p.realname))
    session.add(_audit(p.tenant_id, p, "group.member.role", membership_id, {"roles": sorted(set(role_codes))}))
    return target


async def set_member_scope(session: AsyncSession, p: PrincipalContext, membership_id: int,
                           biz_tenant_ids: list[int]) -> SysMembership:
    """管辖范围（覆盖式）：只能授本集团的子公司；传空 = 收回全部管辖。"""
    await _group_membership(session, p, membership_id)
    subs = set(await subsidiary_ids(session, p.tenant_id))
    illegal = sorted(set(biz_tenant_ids) - subs)
    if illegal:
        raise GroupError(f"以下租户不是本集团子公司：{illegal}", "GROUP.INVALID")
    await session.execute(delete(SysGroupMemberScope).where(
        SysGroupMemberScope.group_tenant_id == p.tenant_id,
        SysGroupMemberScope.membership_id == membership_id))  # 同 set_member_role：即时批量 DELETE
    for tid in sorted(set(biz_tenant_ids)):
        session.add(SysGroupMemberScope(id=new_id(), group_tenant_id=p.tenant_id, membership_id=membership_id,
                                        biz_tenant_id=int(tid)))
    session.add(_audit(p.tenant_id, p, "group.member.scope", membership_id, {"biz_tenant_ids": sorted(set(biz_tenant_ids))}))
    return await _group_membership(session, p, membership_id)


async def _group_membership(session: AsyncSession, p: PrincipalContext, membership_id: int) -> SysMembership:
    ms = (await session.execute(select(SysMembership).where(
        SysMembership.id == membership_id, SysMembership.tenant_id == p.tenant_id,
        SysMembership.deleted_at.is_(None)))).scalar_one_or_none()
    if ms is None:
        raise GroupError("集团成员不存在", "GROUP.NOT_FOUND")
    return ms


async def subsidiary_ids(session: AsyncSession, group_tenant_id: int) -> list[int]:
    rows = (await session.execute(select(SysTenantRelation.biz_tenant_id).where(
        SysTenantRelation.group_tenant_id == group_tenant_id).order_by(SysTenantRelation.biz_tenant_id))).scalars().all()
    return [int(r) for r in rows]


async def list_members(session: AsyncSession, p: PrincipalContext) -> list[dict]:
    """集团成员清单：成员 + 集团角色 + 管辖范围（P61）。"""
    ms_rows = (await session.execute(select(SysMembership, SysUser).join(SysUser, SysUser.id == SysMembership.user_id)
                                     .where(SysMembership.tenant_id == p.tenant_id, SysMembership.deleted_at.is_(None),
                                            SysMembership.status == 1)
                                     .order_by(SysMembership.id))).all()
    role_rows = (await session.execute(select(SysGroupRole).where(SysGroupRole.group_tenant_id == p.tenant_id))).scalars().all()
    scope_rows = (await session.execute(select(SysGroupMemberScope).where(
        SysGroupMemberScope.group_tenant_id == p.tenant_id))).scalars().all()
    roles: dict[int, list[str]] = {}
    for r in role_rows:
        roles.setdefault(r.membership_id, []).append(r.role_code)
    scopes: dict[int, list[int]] = {}
    for s in scope_rows:
        scopes.setdefault(s.membership_id, []).append(s.biz_tenant_id)
    return [{"membership_id": str(ms.id), "user_id": str(u.id), "email": u.email, "realname": u.realname or "",
             "group_roles": sorted(roles.get(ms.id, [])),
             "scope": sorted(scopes.get(ms.id, [])),
             "scope_names": {str(t): n for t, n in await _tenant_names(session, scopes.get(ms.id, []))}}
            for ms, u in ms_rows]


async def list_subsidiaries(session: AsyncSession, p: PrincipalContext) -> list[dict]:
    rows = (await session.execute(
        select(SysTenantRelation.biz_tenant_id, SysTenant.name, SysTenant.status, SysTenantRelation.gmt_create_time)
        .join(SysTenant, SysTenant.id == SysTenantRelation.biz_tenant_id)
        .where(SysTenantRelation.group_tenant_id == p.tenant_id).order_by(SysTenantRelation.biz_tenant_id))).all()
    return [{"tenant_id": str(t), "name": n, "status": s, "joined_at": at} for t, n, s, at in rows]


async def _tenant_names(session: AsyncSession, ids: list[int]) -> list[tuple[int, str]]:
    if not ids:
        return []
    rows = (await session.execute(select(SysTenant.id, SysTenant.name).where(SysTenant.id.in_(ids)))).all()
    return [(int(a), b) for a, b in rows]


# ── 集团视图（只读；逐次审计） ─────────────────────────────────────────────

async def run_group_reader(group_id: int, tenant_ids: list[int], sql: str, params: dict | None = None) -> list[dict]:
    """以 novacrm_group_reader 身份查询安全视图。

    - SET LOCAL ROLE：事务内切换，结束即还原（应用角色平时不继承该角色的任何权限）
    - app.tenant_ids / app.group_id：只在这里由服务端写入；空集/缺省 → 视图 WHERE 为假 → 查不到任何行
      （fail-closed）；视图还要求租户确在该集团的关系表内（纵深防御）
    - 基表不对 group_reader 授权：它能读的只有 v_group_* 视图（列白名单 + 敏感字段不出）"""
    async with get_engine().connect() as conn:
        trans = await conn.begin()
        try:
            await conn.execute(text("SET LOCAL ROLE novacrm_group_reader"))
            await conn.execute(text("SELECT set_config('app.tenant_ids', :ids, true)"),
                               {"ids": ",".join(str(int(t)) for t in tenant_ids)})
            await conn.execute(text("SELECT set_config('app.group_id', :gid, true)"), {"gid": str(int(group_id))})
            stmt = sql if isinstance(sql, TextClause) else text(sql)  # 兼许已绑定参数的语句对象
            rows = (await conn.execute(stmt, params or {})).mappings().all()
        finally:
            await trans.rollback()
    return [dict(r) for r in rows]


async def group_overview(session: AsyncSession, p: PrincipalContext) -> dict:
    """集团工作台 / 集团视图报表（P55/P57）：按子公司聚合的漏斗、终态、线索/客户数与人员业绩。"""
    tenants = data_tenants(p)
    scope = await _scope_meta(session, p, tenants)
    if not tenants:
        return {"tenants": [], "funnel": [], "ends": [], "performance": [], "leads": [], "customers": [],
                "empty_reason": "无管辖范围（默认空 = 无管辖；须集团账户管理员授予）" if p.is_group else "非集团账户上下文"}
    funnel = await run_group_reader(p.tenant_id, tenants, """
        SELECT tenant_id, tenant_name, stage_code, count(*)::int AS n,
               coalesce(sum(estimate_amount), 0)::float8 AS amount
        FROM v_group_opportunity GROUP BY 1, 2, 3 ORDER BY 2, 3""")
    ends = await run_group_reader(p.tenant_id, tenants, """
        SELECT tenant_id, end_type, count(*)::int AS n, coalesce(sum(estimate_amount), 0)::float8 AS amount
        FROM v_group_opportunity WHERE end_type IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2""")
    performance = await run_group_reader(p.tenant_id, tenants, """
        SELECT tenant_id, tenant_name, owner_name,
               count(*)::int AS total,
               count(*) FILTER (WHERE end_type = 1)::int AS won,
               coalesce(sum(estimate_amount) FILTER (WHERE end_type = 1), 0)::float8 AS won_amount
        FROM v_group_opportunity GROUP BY 1, 2, 3 ORDER BY won_amount DESC, total DESC LIMIT 100""")
    leads = await run_group_reader(p.tenant_id, tenants, "SELECT tenant_id, count(*)::int AS n FROM v_group_lead GROUP BY 1")
    customers = await run_group_reader(p.tenant_id, tenants, "SELECT tenant_id, count(*)::int AS n FROM v_group_customer GROUP BY 1")
    session.add(_audit(p.tenant_id, p, "group.view.overview", p.tenant_id, {"tenants": tenants}))
    return {"tenants": scope, "funnel": funnel, "ends": ends, "performance": performance,
            "leads": leads, "customers": customers,
            "stage_labels": STAGE_LABELS}


async def group_browse(session: AsyncSession, p: PrincipalContext, kind: str, *, tenant_id: int | None,
                       keyword: str = "", page: int = 1, page_size: int = 50) -> dict:
    """子公司只读浏览（P58）：项目 / 客户。未审定报价、标书草稿、轨迹、联系方式均不在视图内（〔R14〕）。"""
    tenants = data_tenants(p)
    if tenant_id is not None and tenant_id not in tenants:
        # 请求参数不能扩大可见集合：越权租户按「不可见」处理，不报错以区分存在性
        tenant_id = None if not tenants else -1
    if kind == "customer":
        sql = """SELECT customer_id AS id, tenant_id, tenant_name, customer_name AS name, owner_name, deal_status, created_at
                 FROM v_group_customer WHERE (:t = 0 OR tenant_id = :t) AND (:kw = '' OR customer_name ILIKE '%' || :kw || '%')
                 ORDER BY created_at DESC LIMIT :lim OFFSET :off"""
    else:
        sql = """SELECT opp_id AS id, tenant_id, tenant_name, project_name AS name, stage_code, end_type,
                        estimate_amount, owner_name, collision_status, created_at
                 FROM v_group_opportunity WHERE (:t = 0 OR tenant_id = :t) AND (:kw = '' OR project_name ILIKE '%' || :kw || '%')
                 ORDER BY created_at DESC LIMIT :lim OFFSET :off"""
    page, page_size = max(1, page), min(max(1, page_size), 200)
    rows = await run_group_reader(p.tenant_id, tenants, sql, {"t": tenant_id or 0, "kw": (keyword or "").strip()[:64],
                                                 "lim": page_size, "off": (page - 1) * page_size})
    session.add(_audit(p.tenant_id, p, "group.view.browse", p.tenant_id,
                       {"kind": kind, "tenants": tenants, "tenant_id": tenant_id, "rows": len(rows)}))
    return {"rows": rows, "page": page, "page_size": page_size}


AI_GOV_FLAGS = ("ff_auto_write", "ff_kill_switch", "ff_memory", "ff_nl2sql", "ff_tools", "ff_local_only")


async def ai_governance(session: AsyncSession, p: PrincipalContext) -> dict:
    """集团 AI 治理（P64）：管辖范围内各子公司的 AI 用量与 AI 开关状态——近 30 天的**汇总**。

    只出聚合数：不读对话/提示词/记忆明细（ITERATIONS §10「不做：集团 AI 明细」；MEMORY §9 集团视图不读任何记忆）。
    数据来自 owner-definer 安全视图 v_group_ai_usage / v_group_ai_flag（列级授权 + app.tenant_ids + 集团关系纵深防御）。"""
    tenants = data_tenants(p)
    scope = await _scope_meta(session, p, tenants)
    if not tenants:
        return {"tenants": [], "usage": [], "flags": [], "totals": None, "window_days": 30, "flag_keys": list(AI_GOV_FLAGS),
                "empty_reason": "无管辖范围（默认空 = 无管辖；须集团账户管理员授予）" if p.is_group else "非集团账户上下文"}
    usage = await run_group_reader(p.tenant_id, tenants, """
        SELECT tenant_id, coalesce(sum(runs), 0)::int AS runs, coalesce(sum(failed), 0)::int AS failed,
               coalesce(sum(degraded), 0)::int AS degraded, coalesce(sum(tokens_in), 0)::bigint AS tokens_in,
               coalesce(sum(tokens_out), 0)::bigint AS tokens_out, coalesce(sum(cost), 0)::float8 AS cost,
               max(last_run_at) AS last_run_at
        FROM v_group_ai_usage GROUP BY tenant_id ORDER BY tenant_id""")
    flags = await run_group_reader(p.tenant_id, tenants,
                                   "SELECT tenant_id, flag_key, enabled FROM v_group_ai_flag ORDER BY 1, 2")
    session.add(_audit(p.tenant_id, p, "group.view.ai_governance", p.tenant_id, {"tenants": tenants}))
    return {"tenants": scope, "usage": usage, "flags": flags, "window_days": 30, "flag_keys": list(AI_GOV_FLAGS),
            "totals": {k: sum(u[k] for u in usage) for k in ("runs", "failed", "degraded", "tokens_in", "tokens_out", "cost")}}


async def _scope_meta(session: AsyncSession, p: PrincipalContext, tenants: list[int]) -> list[dict]:
    names = dict(await _tenant_names(session, tenants))
    return [{"tenant_id": str(t), "name": names.get(t, f"租户{t}")} for t in tenants]


# ── 集团查重 / 撞单仲裁 ───────────────────────────────────────────────────

async def dedup(session: AsyncSession, p: PrincipalContext, project_name: str | None,
                tender_code: str | None) -> list[dict]:
    """集团查重（PRD §3.3 第三通道）：仅同集团子公司间；只返回「是否命中 + 脱敏摘要」；逐次审计。"""
    norm, code = normalize_project(project_name), (tender_code or "").strip()
    if not norm and not code:
        raise GroupError("项目名称与招标编号至少提供一个", "GROUP.INVALID")
    rows = (await session.execute(
        text("SELECT target_tenant_id, target_opp_id, tenant_name, project_name_mask, stage_code, hit_by "
             "FROM fn_group_dedup(:norm, :code, :actor_id, :actor_name)"),
        {"norm": norm, "code": code, "actor_id": p.user_id, "actor_name": p.realname or f"成员{p.user_id}"})).mappings().all()
    return [dict(r) for r in rows]


async def create_collision(session: AsyncSession, p: PrincipalContext, opp_id: int, target_tenant_id: int,
                           target_opp_id: int, reason: str | None) -> str:
    """发起撞单申请：经 SECURITY DEFINER 函数校验同集团 / 确实撞单 / 发起人有权。"""
    urgent = await _is_urgent(session, p.tenant_id, opp_id)
    try:
        await session.execute(
            text("SELECT fn_collision_create(:req_opp, :tgt_tenant, :tgt_opp, :reason, :urgent, :sla, "
                 ":actor_id, :actor_name, :req_id, :act1, :act2)"),
            {"req_opp": int(opp_id), "tgt_tenant": int(target_tenant_id), "tgt_opp": int(target_opp_id),
             "reason": (reason or "")[:400], "urgent": urgent,
             "sla": sla_due(datetime.now(UTC), urgent), "actor_id": p.user_id,
             "actor_name": p.realname or f"成员{p.user_id}", "req_id": new_id(),
             "act1": new_id(), "act2": new_id()})
    except Exception as exc:
        raise _fn_error(exc) from exc
    return "OK"


async def _is_urgent(session: AsyncSession, tenant_id: int, opp_id: int) -> bool:
    from modules.crm.models import CrmOpportunity

    bid_at = (await session.execute(select(CrmOpportunity.estimate_bid_date).where(
        CrmOpportunity.id == opp_id, CrmOpportunity.tenant_id == tenant_id,
        CrmOpportunity.deleted_at.is_(None)))).scalar_one_or_none()
    if bid_at is None:
        return False
    if bid_at.tzinfo is None:
        bid_at = bid_at.replace(tzinfo=UTC)
    return (bid_at - datetime.now(UTC)).days <= 5


async def my_collisions(session: AsyncSession) -> list[dict]:
    """子公司视角的撞单申请（P14）：只看到与自己相关的投影字段。"""
    rows = (await session.execute(text(
        "SELECT id, my_role, my_opp_id, peer_tenant_id, peer_tenant_name, peer_opp_id, project_name, "
        "tender_code, reason, urgent, status, decision_note, sla_due_at, escalated_at, decided_at, created_at "
        "FROM fn_collision_projection()"))).mappings().all()
    return [dict(r) for r in rows]


async def group_collisions(session: AsyncSession, p: PrincipalContext, status: int | None) -> list[dict]:
    """集团侧撞单列表（P60）：集团管理人员只看双方租户均在管辖范围内的；账户管理员看全量。"""
    conds = [CollisionRequest.tenant_id == p.tenant_id, CollisionRequest.deleted_at.is_(None)]
    if status is not None:
        conds.append(CollisionRequest.status == status)
    rows = (await session.execute(select(CollisionRequest).where(*conds)
                                  .order_by(CollisionRequest.id.desc()).limit(200))).scalars().all()
    managed = set(p.managed_tenant_ids)
    names = dict(await _tenant_names(session, sorted({r.requester_tenant_id for r in rows}
                                                     | {r.target_tenant_id for r in rows})))
    now = datetime.now(UTC)
    out = []
    for r in rows:
        if not is_group_admin(p) and not {r.requester_tenant_id, r.target_tenant_id} <= managed:
            continue  # 跨管辖：不由该管理人员裁决
        out.append({
            "id": str(r.id), "requester_tenant_id": str(r.requester_tenant_id),
            "requester_tenant_name": names.get(r.requester_tenant_id, ""),
            "target_tenant_id": str(r.target_tenant_id), "target_tenant_name": names.get(r.target_tenant_id, ""),
            "project_name": r.project_name, "tender_code": r.tender_code, "reason": r.reason, "urgent": r.urgent,
            "status": r.status, "status_label": COLLISION_STATUS.get(r.status, str(r.status)),
            "decision_note": r.decision_note, "arbiter_name": r.arbiter_name,
            "sla_due_at": r.sla_due_at, "escalated_at": r.escalated_at, "decided_at": r.decided_at,
            "sla_hours_left": round((r.sla_due_at - now).total_seconds() / 3600, 1) if r.status == 0 else None,
            "time": r.gmt_create_time})
    return out


async def decide_collision(session: AsyncSession, p: PrincipalContext, request_id: int, decision: int,
                           note: str | None) -> str:
    """裁决（人工作出，FORBIDDEN 给 AI）：执行人 = 服务端解析的当前 membership（函数内比对 GUC）。"""
    if decision not in (1, 2, 3):
        raise GroupError("裁决结果须为 1 归申请方 / 2 归原跟进方 / 3 允许并存", "GROUP.INVALID")
    try:
        label = (await session.execute(
            text("SELECT fn_collision_decide(:id, :decision, :note, :actor_membership, :actor_name)"),
            {"id": int(request_id), "decision": decision, "note": (note or "")[:500],
             "actor_membership": p.membership_id, "actor_name": p.realname or f"成员{p.user_id}"})).scalar_one()
    except Exception as exc:
        raise _fn_error(exc) from exc
    return str(label)


_FN_MESSAGES = {
    "GROUP.NO_CONTEXT": "缺少租户上下文", "GROUP.NOT_TENANT_ADMIN": "仅租户管理员可加入集团",
    "GROUP.INVITE_INVALID": "邀请码无效或已过期", "GROUP.NOT_BIZ_TENANT": "当前租户不是可加入集团的业务租户",
    "GROUP.ALREADY_IN_GROUP": "本租户已隶属一个集团（一个子公司只属于一个集团）",
    "COLLISION.NOT_SAME_GROUP": "双方不在同一集团账户内", "COLLISION.REQUESTER_OPP_NOT_FOUND": "申请方商机不存在或已终态",
    "COLLISION.TARGET_OPP_NOT_FOUND": "被申请方商机不存在或已终态", "COLLISION.NOT_OWNER": "仅商机负责人或管理员/经理可发起撞单申请",
    "COLLISION.PENDING_EXISTS": "这两个项目之间已有在途的撞单申请", "COLLISION.NOT_A_MATCH": "两个项目的名称/招标编号不构成撞单",
    "COLLISION.ACTOR_MISMATCH": "执行人校验失败（请重新登录后重试）", "COLLISION.NOT_FOUND": "撞单申请不存在",
    "COLLISION.ALREADY_DECIDED": "该申请已裁决", "COLLISION.BAD_DECISION": "裁决结果非法",
    "COLLISION.NOTE_REQUIRED": "裁决须填写理由", "COLLISION.NOT_ARBITER": "无权裁决：须为集团账户管理员，或双方租户均在其管辖范围内的集团管理人员",
}


def _fn_error(exc: Exception) -> GroupError:
    """把 SECURITY DEFINER 函数的拒绝映射为可读错误。

    函数以 RAISE EXCEPTION '<错误码>' 拒绝；驱动会把该消息连同 SQL 上下文一起包进异常文本
    （形如「(psycopg.errors.RaiseException) GROUP.INVITE_INVALID [SQL: ...]」），所以在整段文本里按已知
    码扫描。未知异常一律包装为 GROUP.FN_FAILED——不把 SQL 文本回给调用方。"""
    text = str(exc)
    for code in sorted(_FN_MESSAGES, key=len, reverse=True):
        if code in text:
            return GroupError(_FN_MESSAGES[code], code)
    log.error("group definer function failed", error=text[:400])
    return GroupError("集团操作失败（数据库函数拒绝）", "GROUP.FN_FAILED")


def _audit(tenant_id: int, p: PrincipalContext, action: str, target_id, detail: dict) -> SysAuditLog:
    """跨租户动作逐次审计（PRD §3.3）：落集团租户的审计流（P63 跨租户审计日志）。"""
    return SysAuditLog(id=new_id(), tenant_id=tenant_id, category="GROUP", actor_type=1,
                       actor_id=p.user_id, actor_name=p.realname or f"成员{p.user_id}", action=action,
                       target_type="group", target_id=str(target_id), after=detail)


# ── 集团审批（TECH §8 通道 2；PRD §5.4「跨租户审批参与」） ─────────────────

_BIZ_LABELS = {"contract": "合同", "receivables": "回款", "target_review": "目标审核", "perf_plan": "绩效计划",
               "contract_void": "合同作废"}


async def approval_todo(session: AsyncSession, p: PrincipalContext) -> list[dict]:
    """集团审批待办（P56）：我在管辖范围内各子公司的待办任务（经 SECURITY DEFINER 投影函数）。"""
    rows = (await session.execute(text(
        "SELECT task_id, instance_id, biz_tenant_id, tenant_name, biz_type, biz_id, seq, due_at, created_at "
        "FROM fn_group_approval_todo(:u, :g, :m)"),
        {"u": p.user_id, "g": p.tenant_id, "m": p.membership_id})).mappings().all()
    now = datetime.now(UTC)
    return [{"task_id": str(r["task_id"]), "instance_id": str(r["instance_id"]),
             "biz_tenant_id": str(r["biz_tenant_id"]), "biz_tenant_name": r["tenant_name"],
             "biz_type": r["biz_type"], "biz_type_label": _BIZ_LABELS.get(r["biz_type"], r["biz_type"]),
             "biz_id": str(r["biz_id"]), "seq": r["seq"],
             "overdue": bool(r["due_at"] and r["due_at"] < now),
             "due_at": r["due_at"], "source_tenant_id": str(r["biz_tenant_id"]), "time": r["created_at"]}
            for r in rows]


async def approval_projection(session: AsyncSession, p: PrincipalContext, instance_id: int) -> dict:
    """单据只读投影（白名单字段；附件禁止下载）。"""
    try:
        raw = (await session.execute(text(
            "SELECT fn_group_approval_projection(:i, :u, :g, :m)::text"),
            {"i": instance_id, "u": p.user_id, "g": p.tenant_id, "m": p.membership_id})).scalar_one()
    except Exception as exc:
        raise _approval_fn_error(exc) from exc
    import json as _json

    return _json.loads(raw)


async def approval_guard(session: AsyncSession, p: PrincipalContext, instance_id: int) -> int:
    """裁决授权校验在数据库函数内完成（待办归属 + 管辖范围，发起租户侧留痕）；通过则返回发起租户 id。"""
    try:
        return int((await session.execute(text(
            "SELECT fn_group_approval_guard(:i, :u, :g, :m)"),
            {"i": instance_id, "u": p.user_id, "g": p.tenant_id, "m": p.membership_id})).scalar_one())
    except Exception as exc:
        raise _approval_fn_error(exc) from exc


def _approval_fn_error(exc: Exception) -> GroupError:
    text_ = str(exc)
    for code, msg in (("APPROVAL.NOT_FOUND", "审批单不存在"),
                      ("APPROVAL.NOT_ARBITER", "无权处理该审批：须持有其待办，且发起租户在你的管辖范围内")):
        if code in text_:
            return GroupError(msg, code)
    log.error("group approval definer function failed", error=text_[:400])
    return GroupError("集团审批操作失败（数据库函数拒绝）", "GROUP.FN_FAILED")
