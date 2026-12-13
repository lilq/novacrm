"""CC15/CC19 端点治理与托管配置 API（平台运营面）。

- 端点预设/测速：只读展示与运营参考，不改路由；
- 端点配置快照：把当前登记端点写入 ai_managed_config(scope=endpoint_config)，签名可验；
- 托管配置：发布/版本/回滚（HMAC 验签，失败拒绝应用），覆盖范围仅 AI 开关/端点路由/权重。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.endpoint_presets import (EndpointConfigError, list_presets, snapshot_sha)
from infra.db import provide_session
from infra.managed_config import (SCOPES, ManagedConfigError, get_active, list_versions,
                                  publish, rollback)
from infra.snowflake import new_id
from modules.identity.models import SysAuditLog
from modules.identity.service import PrincipalContext

from ..deps import require_principal, require_step_up

router = APIRouter(prefix="/ai/gov", tags=["ai-ops-config"])


def _require_admin(principal: PrincipalContext) -> None:
    if principal.data_scope < 3 and "tenant_admin" not in (principal.roles or []):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "message": "仅租户管理员可操作端点/托管配置"})


async def _require_flag(tenant_id: int, key: str) -> None:
    """CC15/CC19 开关：off 时端点运营/托管配置不可用（行为与其它 AI 能力一致）。"""
    from modules.identity.service import is_flag_on

    if not await is_flag_on(tenant_id, key):
        raise HTTPException(status_code=403, detail={
            "code": "AI.DISABLED", "message": f"AI 能力未开启（{key}）"})


class ScopeBody(BaseModel):
    payload: dict = Field(description="配置对象（禁止代码/脚本 URL，≤64KB）")


class RollbackBody(BaseModel):
    version: int = Field(ge=1)
    approved_by: int | None = Field(default=None, gt=0,
                                    description="第二确认人（maker-checker，不得等于操作人）")


@router.get("/endpoint-presets")
async def endpoint_presets(principal: PrincipalContext = Depends(require_principal)):
    await _require_flag(principal.tenant_id, "ff_endpoint_ops")
    return {"code": "OK", "data": {"presets": list_presets()}}


@router.get("/endpoints/export")
async def export_endpoints(session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    """端点配置导出为 YAML（运营参考；密钥只存引用，导出不含明文/密文）。"""
    from ai.endpoint_presets import export_yaml
    from ai.endpoint_models import AiModelEndpoint

    _require_admin(principal)
    await _require_flag(principal.tenant_id, "ff_endpoint_ops")
    rows = (await session.execute(select(AiModelEndpoint))).scalars().all()
    payload = [{
        "endpoint_id": r.endpoint_id, "kind": r.kind, "provider": r.provider,
        "model": r.model, "ctx_window": r.ctx_window, "out_max": r.out_max,
        "capabilities": list(r.capabilities or []), "serving": r.serving,
        "status": r.status, "max_concurrency": r.max_concurrency,
        "data_class_max": r.data_class_max,
    } for r in rows]
    return {"code": "OK", "data": {"yaml": export_yaml(payload), "count": len(payload)}}


@router.get("/route-preview/{route_key}")
async def route_preview(route_key: str, serving: str | None = None,
                        data_class: int | None = None,
                        principal: PrincipalContext = Depends(require_principal)):
    """路由预览：给定 route_key 展示候选端点与过滤后的实际可用顺序（不改路由）。"""
    from ai.endpoint_presets import EndpointConfigError
    from ai.routes_registry import RouteError, resolve_candidates

    _require_admin(principal)
    await _require_flag(principal.tenant_id, "ff_endpoint_ops")
    try:
        candidates = resolve_candidates(route_key, serving=serving, call_data_class=data_class)
    except (RouteError, EndpointConfigError) as exc:
        raise HTTPException(status_code=409, detail={"code": "ROUTE.NO_CANDIDATE",
                                                     "message": str(exc)}) from exc
    return {"code": "OK", "data": {
        "route_key": route_key, "serving": serving, "call_data_class": data_class,
        "chosen": candidates[0]["endpoint_id"], "candidates": [{
            "endpoint_id": e["endpoint_id"], "serving": e.get("serving"),
            "provider": e.get("provider"), "model": e.get("model"),
            "ctx_window": e.get("ctx_window"), "data_class_max": e.get("data_class_max"),
        } for e in candidates]}}


@router.post("/endpoints/{endpoint_id}/speed-test")
async def endpoint_speed_test(endpoint_id: str,
                              principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    await _require_flag(principal.tenant_id, "ff_endpoint_ops")
    from infra.endpoint_probe import speed_test

    return {"code": "OK", "data": await speed_test(endpoint_id,
                                                   tenant_id=principal.tenant_id)}


@router.post("/endpoint-config/snapshot")
async def snapshot_endpoint_config(session: AsyncSession = Depends(provide_session),
                                   principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    await _require_flag(principal.tenant_id, "ff_endpoint_ops")
    from ai.endpoint_models import AiModelEndpoint

    rows = (await session.execute(select(AiModelEndpoint))).scalars().all()
    payload = {"endpoints": [{
        "endpoint_id": r.endpoint_id, "kind": r.kind, "provider": r.provider,
        "model": r.model, "ctx_window": r.ctx_window, "out_max": r.out_max,
        "capabilities": list(r.capabilities or []), "serving": r.serving,
        "status": r.status, "max_concurrency": r.max_concurrency,
        "data_class_max": r.data_class_max,
    } for r in rows]}
    try:
        out = await publish(session, scope="endpoint_config", payload=payload,
                            actor_id=principal.user_id, approved_by=principal.user_id)
    except ManagedConfigError as exc:
        raise HTTPException(status_code=422, detail={"code": "CONFIG.INVALID",
                                                     "message": str(exc)}) from exc
    out["snapshot_sha"] = snapshot_sha(payload["endpoints"])
    return {"code": "OK", "data": out}


@router.get("/managed-config/{scope}")
async def managed_config(scope: str, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    _require_admin(principal)
    await _require_flag(principal.tenant_id, "ff_managed_config")
    if scope not in SCOPES:
        raise HTTPException(status_code=404, detail={"code": "CONFIG.SCOPE_UNKNOWN"})
    try:
        active = await get_active(session, scope)
    except ManagedConfigError as exc:
        raise HTTPException(status_code=409, detail={"code": "CONFIG.SIGNATURE_INVALID",
                                                     "message": str(exc)}) from exc
    return {"code": "OK", "data": {"active": active,
                                   "versions": await list_versions(session, scope)}}


@router.post("/managed-config/{scope}")
async def publish_config(scope: str, body: ScopeBody,
                         session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal),
                         _step_up: None = Depends(require_step_up)):
    _require_admin(principal)
    await _require_flag(principal.tenant_id, "ff_managed_config")
    if scope not in SCOPES:
        raise HTTPException(status_code=404, detail={"code": "CONFIG.SCOPE_UNKNOWN"})
    try:
        out = await publish(session, scope=scope, payload=body.payload,
                            actor_id=principal.user_id, approved_by=principal.user_id)
    except ManagedConfigError as exc:
        raise HTTPException(status_code=422, detail={"code": "CONFIG.INVALID",
                                                     "message": str(exc)}) from exc
    session.add(SysAuditLog(
        id=new_id(), tenant_id=principal.tenant_id, category="AI", actor_type=1,
        actor_id=principal.user_id, actor_name=principal.realname or str(principal.user_id),
        action="config.publish", target_type="ai_managed_config",
        target_id=f"{scope}@v{out['version']}", after={"etag": out["etag"]}))
    await session.commit()
    return {"code": "OK", "data": out}


@router.post("/managed-config/{scope}/rollback")
async def rollback_config(scope: str, body: RollbackBody,
                          session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal),
                          _step_up: None = Depends(require_step_up)):
    _require_admin(principal)
    await _require_flag(principal.tenant_id, "ff_managed_config")
    if scope not in SCOPES:
        raise HTTPException(status_code=404, detail={"code": "CONFIG.SCOPE_UNKNOWN"})
    if not body.approved_by or int(body.approved_by) == int(principal.user_id):
        raise HTTPException(status_code=422, detail={
            "code": "CONFIG.CHECKER_REQUIRED",
            "message": "回滚需第二确认人（approved_by 必填且不得等于操作人）"})
    try:
        out = await rollback(session, scope=scope, version=body.version,
                             actor_id=principal.user_id, approved_by=body.approved_by)
    except (ManagedConfigError, EndpointConfigError) as exc:
        raise HTTPException(status_code=409, detail={"code": "CONFIG.ROLLBACK_FAILED",
                                                     "message": str(exc)}) from exc
    session.add(SysAuditLog(
        id=new_id(), tenant_id=principal.tenant_id, category="AI", actor_type=1,
        actor_id=principal.user_id, actor_name=principal.realname or str(principal.user_id),
        action="config.rollback", target_type="ai_managed_config",
        target_id=f"{scope}@v{body.version}",
        after={"new_version": out["version"], "approved_by": body.approved_by}))
    await session.commit()
    return {"code": "OK", "data": out}
