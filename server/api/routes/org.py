"""组织与角色路由（P48：组织树 + 5 内置角色 + 复制裁剪；I0 验收项）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from infra.snowflake import new_id
from modules.identity.models import SysDept, SysMembership, SysMembershipRole, SysRole, SysUser
from modules.identity import service as identity
from ..deps import invalidate_principal_cache, require_principal
from modules.identity.service import PrincipalContext

router = APIRouter(prefix="/org", tags=["org"])


class DeptCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    parent_id: int | None = None
    leader_user_id: int | None = None


class MemberCreate(BaseModel):
    email: str
    realname: str = Field(max_length=64)
    password: str = Field(min_length=8, max_length=128)
    dept_id: int | None = None
    role_codes: list[str] = Field(default_factory=list)


class RoleCreate(BaseModel):
    """复制内置角色后裁剪（builtin=0）。"""

    base_code: str
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=64)
    data_scope: int = Field(default=1, ge=1, le=3)
    permissions: dict = Field(default_factory=dict)


@router.get("/depts")
async def list_depts(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    rows = (await session.execute(select(SysDept).where(SysDept.tenant_id == principal.tenant_id, SysDept.deleted_at.is_(None)).order_by(SysDept.path))).scalars().all()
    return {"code": "OK", "data": [{"id": d.id, "parent_id": d.parent_id, "name": d.name, "path": d.path, "leader_user_id": d.leader_user_id} for d in rows]}


@router.post("/depts", status_code=201)
async def create_dept(body: DeptCreate, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "reason": "仅租户管理员可管理组织"})
    parent_path = "/"
    if body.parent_id:
        parent = (await session.execute(select(SysDept).where(SysDept.id == body.parent_id, SysDept.tenant_id == principal.tenant_id, SysDept.deleted_at.is_(None)))).scalar_one_or_none()
        if parent is None:
            raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
        parent_path = parent.path
    dept = SysDept(id=new_id(), tenant_id=principal.tenant_id, parent_id=body.parent_id, name=body.name, leader_user_id=body.leader_user_id, path=parent_path, creator_id=principal.user_id, creator_name="admin")
    session.add(dept)
    await session.flush()
    # 物化路径 /1/5/12（TECH §3）：段之间必须有分隔符。此前写成 f"{parent_path}{dept.id}"——
    # 父 /1 与子部门 id 5 拼成 "/15"，沿路径找上级全部失效：「本部门及以下」的令牌展开、绩效/轨迹的
    # 子树过滤、部门负责人审批人解析对二级及以下部门都不成立（I7 审批组策略用例实测发现）
    dept.path = f"{parent_path.rstrip('/')}/{dept.id}"
    await session.commit()
    return {"code": "OK", "data": {"id": dept.id, "path": dept.path}}


@router.get("/roles")
async def list_roles(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    rows = (await session.execute(select(SysRole).where(SysRole.tenant_id == principal.tenant_id, SysRole.deleted_at.is_(None)).order_by(SysRole.builtin.desc(), SysRole.id))).scalars().all()
    return {"code": "OK", "data": [{"id": r.id, "code": r.code, "name": r.name, "builtin": r.builtin, "data_scope": r.data_scope, "permissions": r.permissions} for r in rows]}


@router.post("/roles", status_code=201)
async def create_role(body: RoleCreate, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "reason": "仅租户管理员可管理角色"})
    base = (await session.execute(select(SysRole).where(SysRole.tenant_id == principal.tenant_id, SysRole.code == body.base_code, SysRole.deleted_at.is_(None)))).scalar_one_or_none()
    if base is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    dup = (await session.execute(select(SysRole).where(SysRole.tenant_id == principal.tenant_id, SysRole.code == body.code, SysRole.deleted_at.is_(None)))).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["角色 code 已存在"]})
    role = SysRole(id=new_id(), tenant_id=principal.tenant_id, code=body.code, name=body.name, builtin=0,
                   data_scope=body.data_scope, permissions=body.permissions or base.permissions,
                   creator_id=principal.user_id, creator_name="admin")
    session.add(role)
    await session.commit()
    return {"code": "OK", "data": {"id": role.id, "code": role.code}}


@router.get("/members")
async def list_members(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    rows = (
        await session.execute(
            select(SysMembership, SysUser)
            .join(SysUser, SysUser.id == SysMembership.user_id)
            .where(SysMembership.tenant_id == principal.tenant_id, SysMembership.deleted_at.is_(None))
        )
    ).all()
    data = []
    for ms, user in rows:
        role_rows = (
            await session.execute(
                select(SysRole).join(SysMembershipRole, SysMembershipRole.role_id == SysRole.id)
                .where(SysMembershipRole.membership_id == ms.id, SysMembershipRole.deleted_at.is_(None))
            )
        ).scalars().all()
        data.append({
            "membership_id": ms.id, "user_id": user.id, "email": user.email, "realname": user.realname,
            "status": ms.status, "dept_id": ms.dept_id, "roles": [{"code": r.code, "name": r.name, "data_scope": r.data_scope} for r in role_rows],
        })
    return {"code": "OK", "data": data}


@router.post("/members", status_code=201)
async def create_member(body: MemberCreate, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """新增成员：创建/复用统一身份 + membership + 角色（一人一号跨租户，TECH §3）。"""
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "reason": "仅租户管理员可添加成员"})
    user = (await session.execute(select(SysUser).where(SysUser.email == body.email))).scalar_one_or_none()
    if user is None:
        if not any(ch.isdigit() for ch in body.password) or not any(ch.isalpha() for ch in body.password):
            raise HTTPException(status_code=400, detail={"code": "AUTH.WEAK_PASSWORD"})
        from infra.security import hash_password

        user = SysUser(id=new_id(), email=body.email, password_hash=hash_password(body.password), realname=body.realname, creator_id=principal.user_id, creator_name="admin")
        session.add(user)
        await session.flush()
    dup = (await session.execute(select(SysMembership).where(SysMembership.user_id == user.id, SysMembership.tenant_id == principal.tenant_id, SysMembership.deleted_at.is_(None)))).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["该用户已是本租户成员"]})
    ms = SysMembership(id=new_id(), tenant_id=principal.tenant_id, user_id=user.id, status=1, dept_id=body.dept_id, joined_at=func_now(), creator_id=principal.user_id, creator_name="admin")
    session.add(ms)
    await session.flush()
    for code in body.role_codes:
        role = (await session.execute(select(SysRole).where(SysRole.tenant_id == principal.tenant_id, SysRole.code == code, SysRole.deleted_at.is_(None)))).scalar_one_or_none()
        if role is None:
            raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND", "errors": [f"角色不存在: {code}"]})
        session.add(SysMembershipRole(id=new_id(), tenant_id=principal.tenant_id, membership_id=ms.id, role_id=role.id, creator_id=principal.user_id, creator_name="admin"))
    await session.commit()
    return {"code": "OK", "data": {"membership_id": ms.id, "user_id": user.id}}


@router.post("/members/{membership_id}/assign-dept")
async def assign_dept(membership_id: int, body: dict, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """成员调岗（I1 GATE-1 闭包属性测试的触发面：调岗后可读集合即时变化）。"""
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "reason": "仅租户管理员可调岗"})
    ms = (await session.execute(select(SysMembership).where(SysMembership.id == membership_id, SysMembership.tenant_id == principal.tenant_id, SysMembership.deleted_at.is_(None)))).scalar_one_or_none()
    if ms is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    ms.dept_id = body.get("dept_id")
    ms.modifier_id, ms.modifier_name = principal.user_id, "admin"
    await session.commit()
    # 语义验证点：调岗后该成员 caller_tokens 中的 p:d:* 集合变化（deps.principal 缓存随会话失效，I1 落 acl_epoch）
    from infra.cache import get_valkey

    await invalidate_principal_cache(ms.user_id, principal.tenant_id)  # 调岗即时生效（key 带版本号）
    return {"code": "OK", "data": {"membership_id": ms.id, "dept_id": ms.dept_id}}


def func_now():
    from sqlalchemy import func

    return func.now()
