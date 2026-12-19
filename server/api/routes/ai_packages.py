"""CC12 技能包 API：市场列表/详情、平台注册与审核、租户安装/卸载/回滚。

安全：注册只接受声明式 manifest（lint fail-closed）；审核必须 HMAC 验签 + maker-checker +
eval_gate_id；安装不能放宽 effect；`ff_skill_packages=off` 时市场只读。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai.packages.manifest import lint_manifest
from ai.packages.service import (PackageError, approve_package, get_package_detail,
                                 install_package, installed_commands, list_packages,
                                 register_package, retire_package, rollback_package,
                                 uninstall_package)
from infra.db import provide_session
from modules.identity.service import PrincipalContext

from ..deps import require_principal

router = APIRouter(prefix="/ai/packages", tags=["ai-packages"])


class RegisterBody(BaseModel):
    manifest: dict = Field(description="nova-package.yaml 解析后的对象")


class ApproveBody(BaseModel):
    version: str = Field(min_length=1, max_length=32)
    eval_gate_id: str = Field(min_length=1, max_length=128)


class InstallBody(BaseModel):
    version: str | None = Field(default=None, max_length=32)


class RetireBody(BaseModel):
    reason: str = Field(default="", max_length=200)


def _require_admin(principal: PrincipalContext) -> None:
    if principal.data_scope < 3 and "tenant_admin" not in (principal.roles or []):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "message": "仅租户管理员可安装/管理技能包"})


@router.get("")
async def packages(session: AsyncSession = Depends(provide_session),
                   principal: PrincipalContext = Depends(require_principal)):
    from modules.identity.service import is_flag_on

    enabled = await is_flag_on(principal.tenant_id, "ff_skill_packages")
    return {"code": "OK", "data": {"enabled": enabled,
                                   "packages": await list_packages(session, principal.tenant_id)}}


@router.get("/commands")
async def package_commands(session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    """CC12：已安装包声明的 Copilot 快捷指令（声明式；未开启/无包返回空）。"""
    from modules.identity.service import is_flag_on

    enabled = await is_flag_on(principal.tenant_id, "ff_skill_packages")
    return {"code": "OK", "data": {
        "enabled": enabled,
        "commands": (await installed_commands(session, principal.tenant_id)) if enabled else [],
    }}


@router.get("/{package_id}")
async def package_detail(package_id: str, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    try:
        return {"code": "OK", "data": await get_package_detail(
            session, principal.tenant_id, package_id)}
    except PackageError as exc:
        raise HTTPException(status_code=404, detail={"code": "PACKAGE.NOT_FOUND",
                                                     "message": str(exc)}) from exc


@router.post("/register", status_code=201)
async def register(body: RegisterBody, session: AsyncSession = Depends(provide_session),
                   principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    lint = lint_manifest(body.manifest)
    if not lint["ok"]:
        raise HTTPException(status_code=422, detail={"code": "PACKAGE.INVALID",
                                                     "errors": lint["errors"]})
    try:
        out = await register_package(
            session, tenant_id=principal.tenant_id, data=body.manifest,
            actor_id=principal.user_id, actor_name=principal.realname)
    except PackageError as exc:
        raise HTTPException(status_code=409, detail={"code": "PACKAGE.CONFLICT",
                                                     "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.post("/{package_id}/approve")
async def approve(package_id: str, body: ApproveBody,
                  session: AsyncSession = Depends(provide_session),
                  principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    try:
        out = await approve_package(
            session, tenant_id=principal.tenant_id, package_id=package_id, version=body.version,
            approver=principal.realname, eval_gate_id=body.eval_gate_id,
            actor_id=principal.user_id, actor_name=principal.realname)
    except PackageError as exc:
        raise HTTPException(status_code=409, detail={"code": "PACKAGE.APPROVE_FAILED",
                                                     "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.post("/{package_id}/install")
async def install(package_id: str, body: InstallBody,
                  session: AsyncSession = Depends(provide_session),
                  principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    from modules.identity.service import is_flag_on

    if not await is_flag_on(principal.tenant_id, "ff_skill_packages"):
        raise HTTPException(status_code=403, detail={"code": "PACKAGE.DISABLED",
                                                     "message": "技能包未开启（ff_skill_packages）"})
    try:
        out = await install_package(
            session, tenant_id=principal.tenant_id, package_id=package_id,
            version=body.version, actor_id=principal.user_id, actor_name=principal.realname)
    except PackageError as exc:
        raise HTTPException(status_code=409, detail={"code": "PACKAGE.INSTALL_FAILED",
                                                     "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.post("/{package_id}/uninstall")
async def uninstall(package_id: str, session: AsyncSession = Depends(provide_session),
                    principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    try:
        out = await uninstall_package(session, tenant_id=principal.tenant_id,
                                      package_id=package_id, actor_id=principal.user_id,
                                      actor_name=principal.realname)
    except PackageError as exc:
        raise HTTPException(status_code=404, detail={"code": "PACKAGE.NOT_INSTALLED",
                                                     "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.post("/{package_id}/rollback")
async def rollback(package_id: str, session: AsyncSession = Depends(provide_session),
                   principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    try:
        out = await rollback_package(session, tenant_id=principal.tenant_id,
                                     package_id=package_id, actor_id=principal.user_id,
                                     actor_name=principal.realname)
    except PackageError as exc:
        raise HTTPException(status_code=409, detail={"code": "PACKAGE.ROLLBACK_FAILED",
                                                     "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": out}


@router.post("/{package_id}/retire")
async def retire(package_id: str, body: RetireBody | None = None,
                 session: AsyncSession = Depends(provide_session),
                 principal: PrincipalContext = Depends(require_principal)):
    """包退役：已安装租户回退上一版本（无上一版则撤销安装）；平台包仅平台运营可退役。"""
    _require_admin(principal)
    from modules.identity.service import is_flag_on

    if not await is_flag_on(principal.tenant_id, "ff_skill_packages"):
        raise HTTPException(status_code=403, detail={"code": "PACKAGE.DISABLED",
                                                     "message": "技能包未开启（ff_skill_packages）"})
    try:
        out = await retire_package(
            session, tenant_id=principal.tenant_id, package_id=package_id,
            actor_id=principal.user_id, actor_name=principal.realname,
            reason=(body.reason if body else ""))
    except PackageError as exc:
        raise HTTPException(status_code=409, detail={"code": "PACKAGE.RETIRE_FAILED",
                                                     "message": str(exc)}) from exc
    await session.commit()
    return {"code": "OK", "data": out}
