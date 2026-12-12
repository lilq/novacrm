"""Skill 生命周期治理（W3；AI_SKILLS_DESIGN §4/§6/§8）。

- `/ai/skills/registry`：平台运营面——状态机（active/gray/deprecated/quarantined/...）、
  灰度租户白名单、发布/回滚；仅 platform_admin。
- `/ai/skills/overlays`：租户管理员面——六键 overlay 只收窄、maker-checker、24h 冷却。
- `/ai/skills/effective/{skill_id}`：当前租户实际生效版本（灰度/overlay/兼容性一次看清）。

运行期装配走 `ai.skill_registry.resolve_skill`；本路由只做治理操作与展示，不执行技能。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.skill_loader import get_skill, load_skills
from ai.skill_registry import (
    AiSkill,
    AiSkillOverlay,
    SkillNotAvailable,
    SkillRegistryError,
    confirm_skill_overlay,
    propose_skill_overlay,
    resolve_skill,
    set_overlay_state,
    set_skill_status,
    sync_registry,
)
from infra.db import provide_session
from modules.identity.models import SysMembership, SysRole, SysMembershipRole
from modules.identity.service import PrincipalContext

from ..deps import actor_of, require_principal, require_step_up

router = APIRouter(prefix="/ai/skills", tags=["ai-skills"])


def _err(exc: SkillRegistryError) -> HTTPException:
    status = {
        "SKILL.NOT_FOUND": 404,
        "SKILL.OVERLAY_NOT_FOUND": 404,
        "SKILL.OVERLAY_SOD": 409,
        "SKILL.OVERLAY_COOLING": 409,
        "SKILL.OVERLAY_STATE": 409,
        "SKILL.OVERLAY_INCOMPATIBLE": 409,
        "SKILL.TRANSITION": 409,
        "SKILL.OVERLAY_WIDEN": 422,
        "SKILL.OVERLAY_KEY": 422,
        "SKILL.OVERLAY_INVALID": 422,
        "SKILL.GRAY_EMPTY": 422,
        "SKILL.STATUS_INVALID": 422,
        "SKILL.NOT_ACTIVE": 422,
        # EV1/EV2 门禁语义：评测门未过 = 不可处理实体（422）；正文哈希漂移 = 状态冲突（409）
        "SKILL.PAIRED_GATE": 422,
        "SKILL.BODY_DRIFT": 409,
        "SKILL.BODY_HASH_MISSING": 409,
    }.get(exc.code, 422)
    return HTTPException(status_code=status, detail={"code": exc.code, "errors": [str(exc)],
                                                     **exc.detail})


async def _is_platform_admin(session: AsyncSession, principal: PrincipalContext) -> bool:
    """平台运营 = 显式 user_id 白名单（NOVA_PLATFORM_ADMIN_IDS）或既有 platform_admin 角色。

    不新增可自授的租户角色：租户管理员能加成员/授角色，若 platform_admin 是租户角色，
    等于任何租户管理员都能把自己提升为跨租户发布者。"""
    from infra.config import get_settings

    allow = {x.strip() for x in (get_settings().platform_admin_ids or "").split(",") if x.strip()}
    if str(principal.user_id) in allow:
        return True
    roles = (await session.execute(
        select(SysRole.code).join(SysMembershipRole, SysMembershipRole.role_id == SysRole.id)
        .where(SysMembershipRole.membership_id == principal.membership_id))).scalars().all()
    return "platform_admin" in roles or "*" in roles


def _require_tenant_admin(principal: PrincipalContext) -> None:
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "errors": ["仅管理员可管理技能 overlay"]})


async def _member_count(session: AsyncSession, tenant_id: int) -> int:
    rows = (await session.execute(
        select(SysMembership.id).where(SysMembership.tenant_id == tenant_id,
                                       SysMembership.deleted_at.is_(None),
                                       SysMembership.status == 1))).scalars().all()
    return len(rows)


async def _can_read_registry(session: AsyncSession, principal: PrincipalContext) -> bool:
    if await _is_platform_admin(session, principal):
        return True
    _require_tenant_admin(principal)
    return True


@router.get("/registry")
async def list_registry(session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """平台技能状态表（首次调用把 Git 技能同步入库；新版本默认 candidate）。

    读面开放给租户管理员（只读全局状态，便于理解本租户为何被停用/待重确认）；
    写面（状态迁移）仍仅平台运营白名单。"""
    await _can_read_registry(session, principal)
    synced = await sync_registry(session)
    rows = (await session.execute(
        select(AiSkill).order_by(AiSkill.domain, AiSkill.skill_id, AiSkill.version))).scalars().all()
    return {"code": "OK", "data": [{
        "skill_id": r.skill_id, "version": r.version, "domain": r.domain,
        "agents": list(r.agents or []), "status": r.status,
        "gray_tenants": [str(t) for t in (r.gray_tenants or [])],
        "body_hash": r.body_hash, "approved_by": r.approved_by,
        "published_at": r.published_at, "retired_at": r.retired_at,
        "superseded_by": r.superseded_by, "quarantine_reason": r.quarantine_reason,
        "time": r.gmt_modify_time or r.gmt_create_time,
    } for r in rows], "synced": synced}


class SkillStatusBody(BaseModel):
    status: str = Field(pattern="^(draft|candidate|gray|active|deprecated|retired|quarantined)$")
    gray_tenants: list[int] | None = None
    reason: str | None = Field(default=None, max_length=255)


@router.post("/registry/{skill_id}/versions/{version}/status")
async def change_skill_status(skill_id: str, version: str, body: SkillStatusBody,
                              session: AsyncSession = Depends(provide_session),
                              principal: PrincipalContext = Depends(require_principal)):
    """状态迁移：candidate→gray→active；active→deprecated（回滚）；→quarantined（熔断）。"""
    if not await _is_platform_admin(session, principal):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "errors": ["仅平台管理员可发布/隔离技能"]})
    uid, uname = actor_of(principal)
    # EV1：flag 开启时 candidate→gray 前置 paired replay 门（平台级开关，平台管理员操作面）
    from modules.identity.service import is_flag_on

    require_paired = body.status == "gray" and await is_flag_on(None, "ff_eval_paired_replay")
    try:
        out = await set_skill_status(
            session, skill_id, version, body.status, gray_tenants=body.gray_tenants,
            reason=body.reason, actor_id=uid, actor_name=uname,
            require_paired_gate=require_paired)
    except SkillRegistryError as exc:
        raise _err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.get("/effective/{skill_id}")
async def effective_for_tenant(skill_id: str, session: AsyncSession = Depends(provide_session),
                               principal: PrincipalContext = Depends(require_principal)):
    """当前租户实际生效版本（灰度命中/overlay 版本绑定/兼容性）。"""
    _require_tenant_admin(principal)
    try:
        resolved = await resolve_skill(session, principal.tenant_id, skill_id)
    except SkillNotAvailable as exc:
        return {"code": "OK", "data": {"skill_id": skill_id, "available": False,
                                       "code": exc.code, "reason": str(exc), **exc.detail}}
    return {"code": "OK", "data": {
        "skill_id": skill_id, "available": True, "version": resolved.version,
        "state": resolved.state, "gray": resolved.gray,
        "max_effect": resolved.max_effect, "autonomy": resolved.autonomy,
        "denied_tools": list(resolved.denied_tools),
        "overlay_id": str(resolved.overlay_id) if resolved.overlay_id else None,
        "overlay_state": resolved.overlay_state,
        "rebased_from": resolved.rebased_from, "reason": resolved.reason,
    }}


@router.get("/overlays")
async def list_skill_overlays(session: AsyncSession = Depends(provide_session),
                              principal: PrincipalContext = Depends(require_principal)):
    """租户 overlay 列表 + 与当前 active 版本的兼容性（不兼容 = 需重确认）。"""
    _require_tenant_admin(principal)
    rows = (await session.execute(
        select(AiSkillOverlay).where(AiSkillOverlay.tenant_id == principal.tenant_id)
        .order_by(AiSkillOverlay.id.desc()).limit(200))).scalars().all()
    active = {
        r.skill_id: r for r in (await session.execute(
            select(AiSkill).where(AiSkill.status == "active"))).scalars().all()
    }
    data = []
    for r in rows:
        compat = True
        reason = None
        act = active.get(r.skill_id)
        if act is not None:
            try:
                spec = get_skill(r.skill_id, act.version)
                compat = int(spec.overlay_schema_version) == int(r.overlay_schema_version or 1)
                if not compat:
                    reason = (f"平台 active {act.version} 的 overlay schema "
                              f"v{spec.overlay_schema_version} 与 overlay v{r.overlay_schema_version} 不兼容")
            except Exception as exc:  # noqa: BLE001 — 展示面不因单技能加载失败 500
                reason = f"active 版本正文不可用：{exc}"
        data.append({
            "id": str(r.id), "skill_id": r.skill_id, "base_version": r.base_version,
            "overlay_schema_version": r.overlay_schema_version, "patch": r.patch,
            "state": r.state, "compatible": compat, "compatibility_reason": reason,
            "proposed_by": str(r.proposed_by),
            "confirmed_by": str(r.confirmed_by) if r.confirmed_by else None,
            "cooling_until": r.cooling_until, "effective_from": r.effective_from,
            "rebased_to": r.rebased_to, "audit_note": r.audit_note,
            "time": r.gmt_create_time,
        })
    return {"code": "OK", "data": data}


class SkillOverlayBody(BaseModel):
    skill_id: str = Field(max_length=128)
    patch: dict = Field(default_factory=dict)
    base_version: str | None = Field(default=None, max_length=32)
    note: str | None = Field(default=None, max_length=255)


@router.post("/overlays", status_code=201)
async def create_skill_overlay(body: SkillOverlayBody,
                               session: AsyncSession = Depends(provide_session),
                               principal: PrincipalContext = Depends(require_principal)):
    """提交 overlay（结构校验 + 只收窄单调性；单管理员 24h 冷却，双人确认后生效）。"""
    _require_tenant_admin(principal)
    uid, _ = actor_of(principal)
    try:
        out = await propose_skill_overlay(
            session, principal.tenant_id, body.skill_id, patch=body.patch,
            proposed_by=uid, note=body.note, base_version=body.base_version,
            single_admin=(await _member_count(session, principal.tenant_id)) <= 1)
    except SkillRegistryError as exc:
        raise _err(exc) from exc
    except Exception as exc:  # get_skill 未注册/正文非法 → 422（不 500）
        raise HTTPException(status_code=422, detail={"code": "SKILL.OVERLAY_INVALID",
                                                     "errors": [str(exc)[:300]]}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


class OverlayStateBody(BaseModel):
    note: str | None = Field(default=None, max_length=255)


@router.post("/overlays/{overlay_id}/confirm")
async def confirm_skill_overlay_route(overlay_id: int,
                                      _step_up: None = Depends(require_step_up),
                                      session: AsyncSession = Depends(provide_session),
                                      principal: PrincipalContext = Depends(require_principal)):
    _require_tenant_admin(principal)
    uid, uname = actor_of(principal)
    try:
        out = await confirm_skill_overlay(session, principal.tenant_id, overlay_id, uid,
                                          actor_name=uname)
    except SkillRegistryError as exc:
        raise _err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.post("/overlays/{overlay_id}/{action}")
async def change_skill_overlay_state(overlay_id: int, action: str,
                                     body: OverlayStateBody | None = None,
                                     _step_up: None = Depends(require_step_up),
                                     session: AsyncSession = Depends(provide_session),
                                     principal: PrincipalContext = Depends(require_principal)):
    """action = withdraw（撤回）| suspend（临时停止）| reactivate（重新确认）。"""
    _require_tenant_admin(principal)
    mapping = {"withdraw": "withdrawn", "suspend": "suspended", "reactivate": "effective"}
    if action not in mapping:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    uid, uname = actor_of(principal)
    try:
        out = await set_overlay_state(session, principal.tenant_id, overlay_id, mapping[action],
                                      uid, actor_name=uname, note=(body.note if body else None))
    except SkillRegistryError as exc:
        raise _err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.get("/catalog")
async def skill_catalog(session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """镜像内技能清单（含未入库的新版本）——供治理页展示「可发布候选」。"""
    await _can_read_registry(session, principal)
    specs = load_skills()
    return {"code": "OK", "data": [{
        "skill_id": s.skill_id, "version": s.version, "domain": s.domain,
        "agents": s.agents, "max_effect": s.max_effect,
        "autonomy_default": s.autonomy_default, "execution_mode": s.execution_mode,
        "overlay_schema_version": s.overlay_schema_version,
        "acceptance": s.acceptance, "path": s.path,
    } for s in sorted(specs.values(), key=lambda x: (x.domain, x.skill_id, x.version))]}
