"""身份与租户域服务（TECH §3/§7）。

关键口径：
- 登录：Argon2id；5 次失败锁 15min（SECURITY §3，退避 15m/1h/6h 由锁定键分级承载）
- JWT：只含 sub/sid/exp，15min（TECH §7〔T4〕）；角色不进 JWT，每请求按 (user_id, X-Tenant-Id) 解析
- caller_tokens（TECH §7〔T40〕）：服务端计算，客户端不可传入；空集=拒绝（G1-1 前置，I0 落函数）
- 内置 5 角色：tenant_admin / sales_manager / sales_rep / bid_head / bid_staff（ADR-018）
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.cache import get_valkey
from infra.db import bind_tenant
from infra.security import hash_password, new_session_id, verify_password
from infra.snowflake import new_id
from .models import SysDept, SysMembership, SysMembershipRole, SysRole, SysTenant, SysUser

BUILTIN_ROLES = [
    {"code": "tenant_admin", "name": "租户管理员", "data_scope": 3, "permissions": {"*": ["*"]}},
    # KB 权限：所有角色可检索（kb.search 工具 required_permission=kb.read）；经理/投标负责人可建档与审核
    # （AI 的 kb.write 提案同样落待审区，权限不因 AI 绕过 maker-checker）
    {"code": "sales_manager", "name": "销售经理", "data_scope": 2,
     "permissions": {"crm": ["read", "write"], "report": ["read"], "kb": ["read", "write", "review"]}},
    {"code": "sales_rep", "name": "销售代表", "data_scope": 1,
     "permissions": {"crm": ["read", "write"], "kb": ["read"]}},
    {"code": "bid_head", "name": "投标部负责人", "data_scope": 2,
     "permissions": {"bid": ["read", "write"], "crm": ["read"], "kb": ["read", "write", "review"]}},
    {"code": "bid_staff", "name": "投标人员", "data_scope": 1,
     "permissions": {"bid": ["read", "write"], "kb": ["read"]}},
]

ACTOR_TYPE_RULE = 3


@dataclass
class PrincipalContext:
    """请求级主体上下文：同一处产出 membership 解析与 caller_tokens（TECH §7〔T40〕）。"""

    user_id: int
    sid: str
    tenant_id: int
    membership_id: int
    roles: list[str] = field(default_factory=list)
    data_scope: int = 1  # 取角色最大范围
    dept_path: str = "/"
    caller_tokens: list[str] = field(default_factory=list)
    # I4：角色 permissions JSON 聚合并真正消费（rbac.has ∩ tool.required_permission）；
    # 此前种子写入的权限面从未被评估，属「配置存在但无效」的治理假象
    permissions: dict[str, list[str]] = field(default_factory=dict)
    # 审计/creator_name 用真实姓名（修复前 actor_of 落「成员{ID}」——审计留痕失真）
    realname: str = ""
    # I7 集团域：仅当 X-Tenant-Id 指向集团账户（sys_tenant.type=2）时有值。
    # 管辖范围默认空 = 无管辖（〔R10〕）；集团账户管理员不因该身份获得数据权限（〔R8〕）
    is_group: bool = False
    # P51 MFA 管理员强制（SECURITY §3.1）：随主体缓存下发，避免每请求查 sys_user
    mfa_enabled: bool = False
    user_created_at: str | None = None  # ISO 字符串（缓存 JSON 可序列化）
    group_roles: list[str] = field(default_factory=list)
    managed_tenant_ids: list[int] = field(default_factory=list)


class LoginError(Exception):
    code = "AUTH.LOGIN_FAILED"


class TenantLockError(Exception):
    code = "AUTH.LOCKED"

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"账户锁定，请 {retry_after} 秒后重试")
        self.retry_after = retry_after


async def register_tenant_with_admin(
    session: AsyncSession, tenant_name: str, admin_email: str, password: str, admin_name: str
) -> tuple[SysTenant, SysUser, SysMembership]:
    """自助注册：创建业务租户 + 管理员账号 + membership + 租户管理员角色（OPS §2.1，W1 静态向导）。"""
    exists = (await session.execute(select(SysUser).where(SysUser.email == admin_email))).scalar_one_or_none()
    if exists:
        raise LoginError("邮箱已被注册")
    tenant_id = new_id()
    # I7 RLS：后续插入的成员/角色/部门/阶段模板行都属于新租户——先把会话绑定到它（WITH CHECK 才会放行）
    await bind_tenant(session, tenant_id)
    tenant = SysTenant(
        id=tenant_id, name=tenant_name, type=1, status=0,
        trial_end_at=None,  # 试用期 30 天由 rules/ 作业按 OPS §3.1 初始化（I0 手工 seed 口径）
        creator_id=0, creator_name="system",
    )
    user = SysUser(id=new_id(), email=admin_email, password_hash=hash_password(password), realname=admin_name, status=0, creator_id=0, creator_name="system")
    membership = SysMembership(id=new_id(), tenant_id=tenant.id, user_id=user.id, status=1, joined_at=func.now(), creator_id=0, creator_name="system")
    session.add_all([tenant, user, membership])

    await seed_builtin_roles(session, tenant.id)
    admin_role = (await session.execute(select(SysRole).where(SysRole.tenant_id == tenant.id, SysRole.code == "tenant_admin"))).scalar_one()
    session.add(SysMembershipRole(id=new_id(), tenant_id=tenant.id, membership_id=membership.id, role_id=admin_role.id, creator_id=0, creator_name="system"))

    root_dept = SysDept(id=new_id(), tenant_id=tenant.id, parent_id=None, name="总部", path="/", creator_id=0, creator_name="system")
    session.add(root_dept)
    await session.flush()
    root_dept.path = f"/{root_dept.id}"

    await seed_default_stage_template(session, tenant.id)
    return tenant, user, membership


async def seed_default_stage_template(session: AsyncSession, tenant_id: int) -> None:
    """核心通用阶段模板 + 明细（TECH §4.3 〔T23〕source=core，is_default=true）。"""
    from modules.crm.models import CrmOpportunityStage, CrmStageTemplate

    template = CrmStageTemplate(
        id=new_id(), tenant_id=tenant_id, code="core_default", name="通用项目阶段",
        source="core", is_default=True, creator_id=0, creator_name="system",
    )
    session.add(template)
    await session.flush()
    # 阶段集对齐业务流程（legacy PRD §5.3 + 用户 2026-11-22 定案）：
    # 有效项目 → 投标中（投标申请受理自动推进，投标中心 I6 前以投标三要素准入闸过渡）→
    # 已开标（待填写中标/失标分析报告）→ 中标/失标（终态，报告归档后方可置位）
    for spec in (
        {"code": "valid", "name": "有效项目", "rate": 20, "order": 1},
        {"code": "bidding", "name": "投标中", "rate": 50, "order": 2, "system_driven": True},
        {"code": "opened", "name": "已开标", "rate": 70, "order": 3},
        {"code": "won", "name": "中标", "rate": 100, "order": 4, "terminal": True, "end_type": 1},
        {"code": "lost", "name": "失标", "rate": 0, "order": 5, "terminal": True, "end_type": 2},
        {"code": "closed", "name": "合同签订", "rate": 100, "order": 6, "terminal": True, "end_type": 3},
    ):
        session.add(
            CrmOpportunityStage(
                id=new_id(), tenant_id=tenant_id, template_id=template.id,
                code=spec["code"], name=spec["name"], rate=spec["rate"], order_num=spec["order"],
                is_terminal=spec.get("terminal", False), end_type=spec.get("end_type"),
                system_driven=spec.get("system_driven", False),
                creator_id=0, creator_name="system",
            )
        )


async def seed_builtin_roles(session: AsyncSession, tenant_id: int) -> None:
    """内置 5 角色（builtin=1，不可删）；支持复制后裁剪（builtin=0）。

    已存在的 builtin 角色按当前代码定义**同步** permissions/data_scope——内置角色是代码资产，
    租户定制走「复制后裁剪」；不同步会让新增能力（如 KB 读写）在老租户永远不可用。
    """
    rows = (await session.execute(select(SysRole).where(SysRole.tenant_id == tenant_id))).scalars().all()
    by_code = {r.code: r for r in rows}
    for spec in BUILTIN_ROLES:
        row = by_code.get(spec["code"])
        if row is None:
            session.add(SysRole(id=new_id(), tenant_id=tenant_id, code=spec["code"], name=spec["name"],
                                builtin=1, data_scope=spec["data_scope"], permissions=spec["permissions"],
                                creator_id=0, creator_name="system"))
        elif row.builtin:
            row.name = spec["name"]
            row.data_scope = spec["data_scope"]
            row.permissions = spec["permissions"]


async def resolve_membership(session: AsyncSession, user_id: int, tenant_id: int) -> PrincipalContext | None:
    """按 (user_id, X-Tenant-Id) 解析 membership 与角色，产出 caller_tokens（TECH §7〔T40〕）。"""
    ms = (
        await session.execute(
            select(SysMembership).where(
                SysMembership.user_id == user_id,
                SysMembership.tenant_id == tenant_id,
                SysMembership.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if ms is None or ms.status in (2, 3):  # 禁用/离职：不产出上下文（角色解析同一处 fail-closed）
        return None

    user_row = (
        await session.execute(select(SysUser.realname, SysUser.totp_enabled, SysUser.gmt_create_time)
                              .where(SysUser.id == user_id))
    ).first()

    role_rows = (
        await session.execute(
            select(SysRole, SysMembershipRole)
            .join(SysMembershipRole, SysMembershipRole.role_id == SysRole.id)
            .where(SysMembershipRole.membership_id == ms.id, SysMembershipRole.deleted_at.is_(None))
        )
    ).all()
    roles = [r.code for r, _ in role_rows]
    data_scope = max((r.data_scope for r, _ in role_rows), default=1)
    # 权限并集（多角色取宽）：domain → actions
    perms: dict[str, set[str]] = {}
    for r, _ in role_rows:
        for domain, acts in (r.permissions or {}).items():
            perms.setdefault(domain, set()).update(acts)

    dept_path = "/"
    if ms.dept_id:
        dept = (await session.execute(select(SysDept).where(SysDept.id == ms.dept_id, SysDept.deleted_at.is_(None)))).scalar_one_or_none()
        if dept:
            dept_path = dept.path

    # caller_tokens 闭包（服务端算，客户端不可传入；TECH §7〔T40〕/TOOLS §4.4）
    # p:u 是「个人」令牌：个人知识空间（manual_upload）按用户隔离，不能只靠 p:t 租户令牌。
    tokens = [f"p:t:{tenant_id}", f"p:m:{ms.id}", f"p:u:{user_id}", "p:x"]
    tokens += [f"p:r:{code}" for code in roles]
    if dept_path and dept_path != "/":
        for seg in [p for p in dept_path.split("/") if p]:
            tokens.append(f"p:d:{seg}")
    tokens += [f"p:o:{ms.id}", f"p:c:{ms.id}"]

    # 集团账户上下文：集团角色（sys_group_role）与管辖范围（sys_group_member_scope ∩ 现有集团关系）
    is_group, group_roles, managed = False, [], []
    tenant_type = (await session.execute(select(SysTenant.type).where(SysTenant.id == tenant_id))).scalar_one_or_none()
    if tenant_type == 2:
        from modules.group.models import SysGroupMemberScope, SysGroupRole, SysTenantRelation

        is_group = True
        group_roles = sorted(r for (r,) in (await session.execute(
            select(SysGroupRole.role_code).where(SysGroupRole.group_tenant_id == tenant_id,
                                                 SysGroupRole.membership_id == ms.id))).all())
        managed = sorted(x for (x,) in (await session.execute(
            select(SysGroupMemberScope.biz_tenant_id)
            .join(SysTenantRelation, (SysTenantRelation.biz_tenant_id == SysGroupMemberScope.biz_tenant_id)
                  & (SysTenantRelation.group_tenant_id == SysGroupMemberScope.group_tenant_id))
            .where(SysGroupMemberScope.group_tenant_id == tenant_id,
                   SysGroupMemberScope.membership_id == ms.id))).all())
        if group_roles:
            tokens.append(f"p:g:{tenant_id}")  # 仅集团成员持有（KB 检索不展开该令牌，KB〔K22〕）

    return PrincipalContext(
        user_id=user_id, sid="", tenant_id=tenant_id, membership_id=ms.id,
        roles=roles, data_scope=data_scope, dept_path=dept_path, caller_tokens=tokens,
        permissions={d: sorted(s) for d, s in perms.items()},
        realname=(user_row[0] if user_row else "") or "",
        is_group=is_group, group_roles=group_roles, managed_tenant_ids=managed,
        mfa_enabled=bool(user_row[1]) if user_row else False,
        user_created_at=user_row[2].isoformat() if user_row and user_row[2] else None,
    )


def kb_tokens(principal: PrincipalContext) -> list[str]:
    """知识库检索用的主体令牌：剔除 p:g（集团令牌）。集团身份不自动解锁子公司的记忆与知识库内容
    （PRD §3.4〔R47〕；obj_principals 展开不含 p:g——KB〔K22〕）。"""
    return [t for t in principal.caller_tokens if not t.startswith("p:g:")]


async def authenticate(session: AsyncSession, email: str, password: str, ip: str | None) -> tuple[SysUser, str]:
    """登录：验证 + 失败锁定（SECURITY §3：5 次失败锁 15min，退避 15m/1h/6h）。"""
    v = get_valkey()
    key = f"login_fail:{email}"
    fails = int(await v.get(key) or 0)
    if fails >= 5:
        # 退避：第 6-10 次 15min、11-20 次 1h、更多 6h
        if fails < 10:
            lock = 15 * 60
        elif fails < 20:
            lock = 60 * 60
        else:
            lock = 6 * 60 * 60
        raise TenantLockError(lock)

    user = (await session.execute(select(SysUser).where(SysUser.email == email))).scalar_one_or_none()
    ok = user is not None and user.status == 0 and verify_password(password, user.password_hash)
    if not ok:
        await v.set(key, fails + 1, ex=15 * 60)
        raise LoginError("邮箱或密码错误")
    await v.delete(key)
    sid = new_session_id()
    await v.hset(f"session:{sid}", mapping={"user_id": user.id, "login_at": int(time.time()), "ip": ip or ""})
    await v.expire(f"session:{sid}", 30 * 86400)
    user.last_login_time = func.now()
    user.last_login_ip = ip
    await session.flush()
    return user, sid


async def is_flag_on(tenant_id: int | None, flag_key: str) -> bool:
    """开关查询（Valkey 缓存 5s；平台级租户级两层，任一开启即 on）。

    范围必须限定：平台级(NULL) + **本租户** 行（2026-11-22 修复：此前不过滤租户，
    任一其他租户的租户级行会触发本租户的判定——跨租户污染）。

    I6 起落在身份域（非 api 路由层）：worker/ 等组装方也要读开关（注入 llm_gateway 做
    local_only 判定），而 api/ 只做路由与 DTO（BUILD §4）——api/routes/flags 保留同名再导出。
    """
    from sqlalchemy import or_

    from infra.db import bind_tenant, provide_session
    from .models import SysFeatureFlag

    v = get_valkey()
    cache_key = f"flag:{tenant_id}:{flag_key}"
    # 缓存读写包降级（kill switch 检查在一切 AI 入口之前，Valkey 挂了不能挂入口）：
    # 缓存只是 5s 加速，不可达时直接查库——开关判定本身必须继续成立。
    try:
        cached = await v.get(cache_key)
    except Exception:
        cached = None
    if cached is not None:
        return cached == "1"
    session_gen = provide_session()
    session = await session_gen.__anext__()
    try:
        # I7 RLS：显式绑定租户——sys_feature_flag 策略为「平台级行(tenant_id IS NULL) ∪ 本租户行」
        await bind_tenant(session, tenant_id)
        conds = [SysFeatureFlag.flag_key == flag_key]
        if tenant_id is None:
            conds.append(SysFeatureFlag.tenant_id.is_(None))  # 平台级查询只看 NULL 行
        else:
            conds.append(or_(SysFeatureFlag.tenant_id.is_(None), SysFeatureFlag.tenant_id == tenant_id))
        rows = (await session.execute(select(SysFeatureFlag).where(*conds))).scalars().all()
    finally:
        await session_gen.aclose()
    on = any(bool(r.enabled) for r in rows)  # 平台级(NULL) + 本租户级任一开启
    try:
        await v.set(cache_key, "1" if on else "0", ex=5)
    except Exception:  # noqa: S110
        pass
    return on


async def is_flag_value(tenant_id: int | None, flag_key: str) -> bool | str | None:
    """三态开关的原始值读取（阶段 3.4 / ADR-054）。

    与 `is_flag_on` 的关键差别：**不做**「平台级 ∪ 租户级任一开即 on」的合并。
    三态开关（off/shadow/on）需要租户级**显式回退**——平台默认开时租户仍可置 off，
    否则 `is_flag_on` 的或运算会让回退永久失效（实施计划 3.4 指出的缺口）。

    取值优先级：租户行 > 平台行 > None（交环境变量 `NOVA_RUNNER_BACKEND`）。
    行内 `value` 列优先（off/shadow/on），无值时回落 `enabled` 布尔（沿用旧语义）。
    """
    from sqlalchemy import or_

    from infra.db import bind_tenant, provide_session
    from .models import SysFeatureFlag

    session_gen = provide_session()
    session = await session_gen.__anext__()
    try:
        # I7 RLS：显式绑定租户——策略为「平台级行(tenant_id IS NULL) ∪ 本租户行」
        await bind_tenant(session, tenant_id)
        conds = [SysFeatureFlag.flag_key == flag_key]
        if tenant_id is None:
            conds.append(SysFeatureFlag.tenant_id.is_(None))
        else:
            conds.append(or_(SysFeatureFlag.tenant_id.is_(None), SysFeatureFlag.tenant_id == tenant_id))
        rows = (await session.execute(select(SysFeatureFlag).where(*conds))).scalars().all()
    finally:
        await session_gen.aclose()

    tenant_row = next((r for r in rows if tenant_id is not None and r.tenant_id == tenant_id), None)
    platform_row = next((r for r in rows if r.tenant_id is None), None)
    row = tenant_row or platform_row
    if row is None:
        return None
    if row.value is not None:
        return row.value  # type: ignore[return-value] —— JSON 列：字符串三态 / 数值 / 布尔
    return bool(row.enabled)
