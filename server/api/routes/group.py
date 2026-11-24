"""集团域路由（I7；BUILD_ITERATIONS §10）。

集团账户上下文（X-Tenant-Id = 集团租户，type=2）：
- P55 集团工作台 / P57 集团视图报表：GET /group/overview（管辖范围内按子公司聚合）
- P58 子公司只读浏览：GET /group/browse/{opportunity|customer}
- P61 集团成员与管辖：/group/members（角色、管辖范围）
- P60 撞单仲裁：/group/collisions（列表 + 裁决）
- P63 跨租户审计日志：GET /group/audit
- 子公司加入：/group/invites（集团发码）

业务租户上下文（X-Tenant-Id = 子公司租户）：
- 开通集团账户：POST /group/open；加入集团：POST /group/join；本集团信息：GET /group/mine
- P14 撞单申请：/collisions/check（集团查重）、/collisions/requests（发起 / 我的申请）

权限：集团能力一律以 sys_group_role 判定——group_admin = 配置权（成员/角色/管辖/邀请），
不含数据权限；group_manager/group_approver = 管辖范围内的数据权限（〔R8〕〔R10〕）。
跨租户读写不在路由层做任何「切租户」动作，全部经 SECURITY DEFINER 函数或只读安全视图。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session, tenant_session
from infra.snowflake import new_id
from modules.approval.models import ApprovalInstance
from modules.approval.service import ApprovalError, apply_biz_result, decide_approval
from modules.group import service as group
from modules.identity.models import SysAuditLog
from modules.identity.service import PrincipalContext, is_flag_on

from ..deps import actor_of, invalidate_principal_cache, require_principal

router = APIRouter(tags=["group"])

_STATUS = {"GROUP.NOT_FOUND": 404, "GROUP.FN_FAILED": 403, "GROUP.WEAK_PASSWORD": 400,
           "GROUP.DUPLICATE": 422, "GROUP.SELF_DEMOTE": 422}


def _err(exc: Exception) -> HTTPException:
    if isinstance(exc, group.GroupError):
        status = _STATUS.get(exc.code, 403 if exc.code.startswith(
            ("COLLISION.", "GROUP.NOT", "GROUP.ALREADY", "GROUP.INVITE", "APPROVAL.NOT_ARBITER", "TARGET.")) else 422)
        return HTTPException(status_code=status, detail={"code": exc.code, "errors": [str(exc)]})
    return HTTPException(status_code=403, detail={"code": "GROUP.FN_FAILED", "errors": [str(exc)[:200]]})


async def _ff_group_on(principal: PrincipalContext) -> None:
    if not await is_flag_on(principal.tenant_id, "ff_group"):
        raise HTTPException(status_code=403, detail={"code": "GROUP.DISABLED",
                                                     "message": "集团账户功能未开启（ff_group），请管理员在设置页开启"})


def _require_group(principal: PrincipalContext) -> None:
    if not principal.is_group:
        raise HTTPException(status_code=403, detail={"code": "GROUP.NOT_GROUP_CONTEXT",
                                                     "errors": ["请在集团账户上下文下操作（切换到集团租户）"]})


def _require_admin(principal: PrincipalContext) -> None:
    _require_group(principal)
    if not group.is_group_admin(principal):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "errors": ["仅集团账户管理员可执行此操作"]})


def _require_data(principal: PrincipalContext) -> None:
    _require_group(principal)
    if not group.is_group_manager(principal):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "errors": ["集团视图数据权限仅授予集团管理/审批人员（集团账户管理员默认无数据权限）"]})


# ── 开通 / 加入（业务租户上下文） ─────────────────────────────────────────

class OpenBody(BaseModel):
    name: str = Field(min_length=2, max_length=64)


@router.post("/group/open", status_code=201)
async def open_group(body: OpenBody, session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """开通集团账户（OPS §2.2）：发起人成为集团账户管理员。平台运营批量开通随 I8（P65）。"""
    await _ff_group_on(principal)
    if "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "errors": ["仅租户管理员可开通集团账户"]})
    if principal.is_group:
        raise _err(group.GroupError("集团账户内不能再开通集团账户", "GROUP.INVALID"))
    try:
        tenant, ms = await group.open_group(session, principal, body.name)
    except group.GroupError as exc:
        raise _err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": {"group_tenant_id": str(tenant.id), "group_name": tenant.name,
                                   "membership_id": str(ms.id)}}


class JoinBody(BaseModel):
    code: str = Field(min_length=4, max_length=32)


@router.post("/group/join")
async def join_group(body: JoinBody, session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """子公司加入集团（子公司管理员持集团发来的一次性邀请码；一个子公司只属于一个集团）。"""
    await _ff_group_on(principal)
    try:
        gid = await group.join_group(session, principal, body.code)
    except group.GroupError as exc:
        raise _err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": {"group_tenant_id": str(gid)}}


@router.get("/group/mine")
async def group_mine(session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """子公司视角：本集团信息（P14 撞单页判断是否已接入集团查重）。"""
    await _ff_group_on(principal)
    return {"code": "OK", "data": await group.my_group(session, principal)}


# ── 撞单（子公司上下文：查重 / 申请） ──────────────────────────────────────

class CheckBody(BaseModel):
    project_name: str | None = Field(default=None, max_length=255)
    tender_code: str | None = Field(default=None, max_length=128)


@router.post("/collisions/check")
async def collision_check(body: CheckBody, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """集团查重（PRD §3.3 第三通道）：只在同一集团子公司间比对，返回脱敏摘要；独立租户恒为空。"""
    await _ff_group_on(principal)
    try:
        hits = await group.dedup(session, principal, body.project_name, body.tender_code)
    except group.GroupError as exc:
        raise _err(exc) from exc
    await session.commit()  # 函数内写入的审计随本事务提交
    return {"code": "OK", "data": {"hits": hits, "hit": bool(hits)}}


class RequestBody(BaseModel):
    opp_id: int
    target_tenant_id: int
    target_opp_id: int
    reason: str | None = Field(default=None, max_length=400)


@router.post("/collisions/requests", status_code=201)
async def collision_create(body: RequestBody, session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    """发起撞单仲裁申请（命中后）：双方商机置「待仲裁」，裁决前均不可提交投标申请。"""
    await _ff_group_on(principal)
    uid, uname = actor_of(principal)
    try:
        await group.create_collision(session, principal, body.opp_id, body.target_tenant_id,
                                     body.target_opp_id, body.reason)
    except group.GroupError as exc:
        raise _err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": {"created": True}}


@router.get("/collisions/requests")
async def collision_mine(session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """我发起的 / 涉及我的撞单申请（投影字段：看不到对方商机的金额、客户、负责人）。"""
    await _ff_group_on(principal)
    return {"code": "OK", "data": await group.my_collisions(session)}


# ── 集团账户上下文 ────────────────────────────────────────────────────────

@router.get("/group/overview")
async def group_overview(session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """集团工作台 + 集团视图报表（P55/P57）：默认只出汇总，按管辖范围裁剪，逐次审计。"""
    await _ff_group_on(principal)
    _require_data(principal)
    data = await group.group_overview(session, principal)
    await session.commit()  # 逐次审计必须落库（GET 路由默认不提交，审计行会随会话关闭丢失）
    return {"code": "OK", "data": data}


@router.get("/group/browse/{kind}")
async def group_browse(kind: str, tenant_id: int | None = None, keyword: str = "", page: int = 1,
                       page_size: int = 50, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """子公司只读浏览（P58）：项目 / 客户；未审定报价、标书草稿、轨迹、联系方式不在视图内。"""
    await _ff_group_on(principal)
    if kind not in ("opportunity", "customer"):
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["kind 须为 opportunity / customer"]})
    _require_data(principal)
    data = await group.group_browse(session, principal, kind, tenant_id=tenant_id, keyword=keyword,
                                    page=page, page_size=page_size)
    await session.commit()
    return {"code": "OK", "data": data}


@router.get("/group/ai-governance")
async def ai_governance(session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """集团 AI 治理（P64）：管辖范围内各子公司的 AI 用量与开关状态——只出汇总，不下钻明细、不读任何记忆。"""
    await _ff_group_on(principal)
    _require_data(principal)
    data = await group.ai_governance(session, principal)
    await session.commit()  # 逐次审计落库
    return {"code": "OK", "data": data}


@router.get("/group/subsidiaries")
async def subsidiaries(session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    await _ff_group_on(principal)
    _require_group(principal)
    return {"code": "OK", "data": await group.list_subsidiaries(session, principal)}


@router.post("/group/invites", status_code=201)
async def create_invite(session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """生成一次性邀请码（明文仅此一次返回，72h 有效）。"""
    await _ff_group_on(principal)
    _require_admin(principal)
    code = await group.create_invite(session, principal)
    await session.commit()
    return {"code": "OK", "data": {"invite_code": code, "expires_in_h": group.INVITE_TTL_H}}


class MemberBody(BaseModel):
    email: str = Field(max_length=255)
    realname: str = Field(min_length=1, max_length=64)
    password: str | None = Field(default=None, max_length=128)
    role_codes: list[str] = Field(default_factory=list, max_length=3)


@router.get("/group/members")
async def list_members(session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """集团成员与管辖（P61）。"""
    await _ff_group_on(principal)
    _require_group(principal)
    return {"code": "OK", "data": await group.list_members(session, principal)}


@router.post("/group/members", status_code=201)
async def add_member(body: MemberBody, session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    await _ff_group_on(principal)
    _require_admin(principal)
    try:
        data = await group.add_group_member(session, principal, body.email, body.realname, body.password,
                                            [c for c in body.role_codes if c != "group_admin"])
    except group.GroupError as exc:
        raise _err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": data}


class RoleBody(BaseModel):
    role_codes: list[str] = Field(default_factory=list, max_length=3)


@router.put("/group/members/{membership_id}/role")
async def set_role(membership_id: int, body: RoleBody, session: AsyncSession = Depends(provide_session),
                   principal: PrincipalContext = Depends(require_principal)):
    """设置集团角色（覆盖式）。group_admin 的授予/移除同样仅限 group_admin。"""
    await _ff_group_on(principal)
    _require_admin(principal)
    try:
        target = await group.set_member_role(session, principal, membership_id, body.role_codes)
    except group.GroupError as exc:
        raise _err(exc) from exc
    await session.commit()
    await invalidate_principal_cache(target.user_id, principal.tenant_id)  # 角色变更即时生效
    return {"code": "OK", "data": {"membership_id": str(membership_id), "role_codes": sorted(set(body.role_codes))}}


class ScopeBody(BaseModel):
    biz_tenant_ids: list[int] = Field(default_factory=list, max_length=500)


@router.put("/group/members/{membership_id}/scope")
async def set_scope(membership_id: int, body: ScopeBody, session: AsyncSession = Depends(provide_session),
                    principal: PrincipalContext = Depends(require_principal)):
    """管辖范围（覆盖式；传空 = 收回全部管辖，默认空 = 无管辖，〔R10〕）。"""
    await _ff_group_on(principal)
    _require_admin(principal)
    try:
        target = await group.set_member_scope(session, principal, membership_id, body.biz_tenant_ids)
    except group.GroupError as exc:
        raise _err(exc) from exc
    await session.commit()
    await invalidate_principal_cache(target.user_id, principal.tenant_id)  # 管辖范围变更即时生效
    return {"code": "OK", "data": {"membership_id": str(membership_id), "biz_tenant_ids": sorted(set(body.biz_tenant_ids))}}


@router.get("/group/collisions")
async def collisions(status: int | None = None, session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """撞单仲裁列表（P60）：待仲裁 / 已裁决，含 SLA 倒计时与升级记录。"""
    await _ff_group_on(principal)
    if not (group.is_group_admin(principal) or group.is_group_manager(principal)):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "errors": ["仅集团管理人员/账户管理员可查看仲裁"]})
    return {"code": "OK", "data": await group.group_collisions(session, principal, status)}


class DecideBody(BaseModel):
    decision: int = Field(ge=1, le=3)  # 1 归申请方 / 2 归原跟进方 / 3 允许并存
    note: str | None = Field(default=None, max_length=500)


@router.post("/group/collisions/{request_id}/decide")
async def decide(request_id: int, body: DecideBody, session: AsyncSession = Depends(provide_session),
                 principal: PrincipalContext = Depends(require_principal)):
    """撞单裁决（人工作出；global_forbidden——AI 连 Plan 都不能产生）。"""
    await _ff_group_on(principal)
    try:
        label = await group.decide_collision(session, principal, request_id, body.decision, body.note)
    except group.GroupError as exc:
        raise _err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": {"id": str(request_id), "decision": body.decision, "label": label}}


# ── 集团审批（P56 集团审批待办；TECH §8 通道 2） ────────────────────────

def _require_group_approver(principal: PrincipalContext) -> None:
    _require_group(principal)
    if not (group.is_group_admin(principal) or group.is_group_manager(principal)):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "errors": ["仅集团审批人/管理人员/账户管理员可处理集团审批"]})


def _group_audit(principal: PrincipalContext, action: str, target_id, detail: dict) -> SysAuditLog:
    return SysAuditLog(id=new_id(), tenant_id=principal.tenant_id, category="GROUP", actor_type=1,
                       actor_id=principal.user_id, actor_name=principal.realname or f"成员{principal.user_id}",
                       action=action, target_type="approval_instance", target_id=str(target_id), after=detail)


@router.get("/group/approvals/todo")
async def approval_todo(session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """集团审批待办：管辖范围内各子公司指向我的待办（只读投影；标注来源租户）。"""
    await _ff_group_on(principal)
    _require_group_approver(principal)
    return {"code": "OK", "data": await group.approval_todo(session, principal)}


@router.get("/group/approvals/{instance_id}")
async def approval_projection(instance_id: int, session: AsyncSession = Depends(provide_session),
                              principal: PrincipalContext = Depends(require_principal)):
    """单据只读投影（按单据类型出白名单字段；附件禁止下载）。"""
    await _ff_group_on(principal)
    _require_group_approver(principal)
    try:
        data = await group.approval_projection(session, principal, instance_id)
    except group.GroupError as exc:
        raise _err(exc) from exc
    session.add(_group_audit(principal, "group.approval.view", instance_id, {}))
    await session.commit()
    return {"code": "OK", "data": data}


class GroupDecideBody(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    comment: str | None = Field(default=None, max_length=500)


@router.post("/group/approvals/{instance_id}/decide")
async def approval_decide(instance_id: int, body: GroupDecideBody,
                          session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """集团审批人裁决（跨租户参与）。

    授权校验在 SECURITY DEFINER 函数 fn_group_approval_guard 内完成（待办归属 + 管辖范围，发起租户侧留痕）；
    通过后才在**发起租户上下文**内执行既有审批写入与业务回调——不放宽任何 RLS 策略。集团侧同步留痕（双侧）。"""
    await _ff_group_on(principal)
    try:
        biz_tenant = await group.approval_guard(session, principal, instance_id)
    except group.GroupError as exc:
        raise _err(exc) from exc
    await session.commit()
    actor = (principal.user_id, principal.realname or f"成员{principal.user_id}")
    async with tenant_session(biz_tenant) as biz:

        async def on_done(status: int, row: ApprovalInstance) -> None:
            await apply_biz_result(biz, biz_tenant, row, status)

        try:
            result = await decide_approval(biz, biz_tenant, instance_id, actor, body.decision, body.comment, on_done)
        except ApprovalError as exc:
            raise HTTPException(status_code=422, detail={"code": "APPROVAL.INVALID", "errors": [str(exc)[:200]]}) from exc
        await biz.commit()
    session.add(_group_audit(principal, "group.approval.decide", instance_id,
                             {"decision": body.decision, "biz_tenant_id": str(biz_tenant), **result}))
    await session.commit()
    return {"code": "OK", "data": {**result, "biz_tenant_id": str(biz_tenant)}}


@router.get("/group/audit")
async def group_audit(category: str = "GROUP", page_size: int = 100,
                      session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """跨租户审计日志（P63）：集团账户视角的跨租户动作（谁/何时/查了哪个租户的什么）。"""
    await _ff_group_on(principal)
    _require_group(principal)
    rows = (await session.execute(
        select(SysAuditLog).where(SysAuditLog.tenant_id == principal.tenant_id,
                                  SysAuditLog.category == category[:32])
        .order_by(SysAuditLog.id.desc()).limit(min(max(1, page_size), 500)))).scalars().all()
    return {"code": "OK", "data": [
        {"id": str(r.id), "actor_id": str(r.actor_id or ""), "actor_name": r.actor_name,
         "actor_type": r.actor_type, "action": r.action, "target_type": r.target_type,
         "target_id": r.target_id, "detail": r.after or r.detail, "time": r.gmt_create_time}
        for r in rows]}
