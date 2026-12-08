"""I7 业务路由（BUILD_ITERATIONS §10 业务功能面）：

- P10 客户合并：/customers/merge/preview、/customers/merge（仅租户管理员）
- P22 外勤轨迹：/track/*（APP 上报；单独同意前置；经理看板；ff_mobile_app 门控）
- P23 目标树 / P24 达成看板：/targets/*、/targets/tree（含达成率与差额）
- P59 集团目标：/group/targets*（集团上下文；分解经 SECURITY DEFINER 函数落子公司镜像）
- P25 考核表：/assessments*
- P35 报表中心：/reports*（确定性 SQL；导出 Excel 需管理员/经理并进审计）
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from infra.audit_chain import audit_write
from infra.db import provide_session
from infra.snowflake import new_id
from modules.crm import merge
from modules.group import service as group
from modules.identity.models import SysAuditLog
from modules.identity.service import PrincipalContext, is_flag_on
from modules.perf import service as perf
from modules.security import service as sec
from modules.track import service as track

from ..deps import actor_of, require_export_slot, require_principal

router = APIRouter(tags=["i7-business"])


def _err(exc: Exception, default: str = "COMMON.INVALID") -> HTTPException:
    """模块错误 → 可读错误码（4xx）；未知异常不外泄。"""
    code = getattr(exc, "code", None)
    if code is None:
        return HTTPException(status_code=422, detail={"code": default, "errors": [str(exc)[:200]]})
    if code.endswith((".NOT_FOUND",)):
        return HTTPException(status_code=404, detail={"code": code, "errors": [str(exc)]})
    if code.endswith((".PERM_DENIED", ".OUT_OF_SCOPE", ".FN_FAILED", ".CONSENT_REQUIRED")):
        return HTTPException(status_code=403, detail={"code": code, "errors": [str(exc)]})
    status = 422
    if getattr(exc, "code", "").endswith((".STATE", ".SUM_TOO_SMALL", ".HAS_CHILDREN", ".READONLY")):
        status = 409
    return HTTPException(status_code=status, detail={"code": code, "errors": [str(exc)],
                                                     **({"extra": exc.extra} if getattr(exc, "extra", None) else {})})


async def _flag(principal: PrincipalContext, key: str, label: str) -> None:
    if not await is_flag_on(principal.tenant_id, key):
        raise HTTPException(status_code=403, detail={"code": "TRACK.DISABLED", "message": f"{label}未开启（{key}）"})


# ── P10 客户合并 ──────────────────────────────────────────────────────────

def _require_admin(principal: PrincipalContext, what: str) -> None:
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "errors": [f"仅租户管理员可{what}"]})


@router.get("/customers/merge/preview")
async def merge_preview(source_id: int, target_id: int, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """合并预览：档案差异 + 将改挂的关联对象数量。"""
    _require_admin(principal, "合并客户")
    try:
        return {"code": "OK", "data": await merge.preview(session, principal, source_id, target_id)}
    except merge.MergeError as exc:
        raise _err(exc) from exc


class MergeBody(BaseModel):
    source_id: int
    target_id: int


@router.post("/customers/merge")
async def merge_customers(body: MergeBody, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """执行合并：来源客户的关联对象改挂到保留客户，来源客户软删进回收站。"""
    _require_admin(principal, "合并客户")
    try:
        data = await merge.merge(session, principal, body.source_id, body.target_id)
    except merge.MergeError as exc:
        raise _err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": data}


# ── P22 外勤轨迹 ──────────────────────────────────────────────────────────

@router.get("/track/status")
async def track_status(session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """当前成员的轨迹同意状态（APP 首次使用显著告知后调用）。"""
    await _flag(principal, "ff_mobile_app", "外勤轨迹")
    return {"code": "OK", "data": await track.status(session, principal)}


class ConsentBody(BaseModel):
    agree: bool


@router.post("/track/consent")
async def track_consent(body: ConsentBody, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """行踪轨迹**单独同意** / 撤回（〔R39〕：不得与隐私政策一揽子同意合并）。撤回即停采并删除已采集轨迹。"""
    await _flag(principal, "ff_mobile_app", "外勤轨迹")
    try:
        data = await track.set_consent(session, principal, body.agree)
    except track.TrackError as exc:
        raise _err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": data}


class Point(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    at: str | None = Field(default=None, max_length=40)
    accuracy_m: int | None = Field(default=None, ge=0, le=100000)
    speed: float | None = Field(default=None, ge=0, le=1000)


class PointsBody(BaseModel):
    points: list[Point] = Field(min_length=1, max_length=500)


@router.post("/track/points", status_code=201)
async def track_points(body: PointsBody, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """轨迹上报（APP 工作时段内低频批量）。未取得单独同意 → 403 TRACK.CONSENT_REQUIRED；坐标对齐 50m 网格。"""
    await _flag(principal, "ff_mobile_app", "外勤轨迹")
    try:
        data = await track.upload(session, principal, [pt.model_dump() for pt in body.points])
    except track.TrackError as exc:
        raise _err(exc) from exc
    await session.commit()
    return {"code": "OK", "data": data}


@router.get("/track/daily")
async def track_daily(day: date = Query(alias="date"), membership_id: int | None = None,
                      session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """某成员某日轨迹（本人；经理/管理员可指定下属）。"""
    await _flag(principal, "ff_mobile_app", "外勤轨迹")
    try:
        return {"code": "OK", "data": await track.daily(session, principal, day, membership_id)}
    except track.TrackError as exc:
        raise _err(exc) from exc


@router.get("/track/members")
async def track_members(day: date = Query(alias="date"), session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """经理轨迹看板：当日有轨迹的成员清单。"""
    await _flag(principal, "ff_mobile_app", "外勤轨迹")
    try:
        return {"code": "OK", "data": await track.members(session, principal, day)}
    except track.TrackError as exc:
        raise _err(exc) from exc


# ── P23/P24 目标树与达成 ──────────────────────────────────────────────────

class TargetBody(BaseModel):
    owner_type: int = Field(ge=1, le=5)
    owner_id: int
    period: str = Field(max_length=7)
    dimension: int = Field(ge=1, le=3)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    parent_target_id: int | None = None
    note: str | None = Field(default=None, max_length=500)


@router.post("/targets", status_code=201)
async def create_target(body: TargetBody, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """制定目标（草稿）。集团目标（owner_type=1）须在集团账户上下文经 /group/targets 制定。"""
    if body.owner_type == 1:
        raise HTTPException(status_code=422, detail={"code": "PERF.INVALID", "errors": ["集团目标请在集团账户上下文制定"]})
    try:
        row = await perf.create_target(session, principal, **body.model_dump())
        await session.commit()
    except perf.PerfError as exc:
        raise _err(exc) from exc
    return {"code": "OK", "data": {"id": str(row.id), "status": row.status}}


class TargetPatch(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    note: str | None = Field(default=None, max_length=500)


@router.patch("/targets/{target_id}")
async def update_target(target_id: int, body: TargetPatch, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    try:
        row = await perf.update_target(session, principal, target_id, body.amount, body.note)
        await session.commit()
    except perf.PerfError as exc:
        raise _err(exc) from exc
    return {"code": "OK", "data": {"id": str(row.id), "amount": str(row.amount), "status": row.status}}


@router.delete("/targets/{target_id}")
async def delete_target(target_id: int, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    try:
        await perf.delete_target(session, principal, target_id)
        await session.commit()
    except perf.PerfError as exc:
        raise _err(exc) from exc
    return {"code": "OK", "data": {"deleted": True}}


@router.get("/targets/tree")
async def target_tree(period: str, session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """目标树 + 达成（P23/P24）：每个节点的下级合计、实际值、达成率与差额。"""
    try:
        return {"code": "OK", "data": await perf.target_tree(session, principal, period)}
    except perf.PerfError as exc:
        raise _err(exc) from exc


@router.post("/targets/{target_id}/submit")
async def submit_target(target_id: int, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """提交目标审核（统一审批引擎；〔R25〕下级合计 ≥ 上级的硬校验）。"""
    try:
        data = await perf.submit_target(session, principal, target_id)
        await session.commit()
    except Exception as exc:
        if getattr(exc, "code", "").startswith(("PERF.", "APPROVAL.")):
            raise _err(exc) from exc
        raise
    return {"code": "OK", "data": data}


# ── P59 集团目标（集团账户上下文） ────────────────────────────────────────

async def _require_group_manager(principal: PrincipalContext) -> None:
    if not await is_flag_on(principal.tenant_id, "ff_group"):
        raise HTTPException(status_code=403, detail={"code": "GROUP.DISABLED", "message": "集团账户功能未开启（ff_group）"})
    if not group.is_group_manager(principal):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "errors": ["集团目标的制定与分解仅限集团管理人员（管辖范围内）"]})


class GroupTargetBody(BaseModel):
    period: str = Field(max_length=7)
    dimension: int = Field(ge=1, le=3)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    note: str | None = Field(default=None, max_length=500)


@router.post("/group/targets", status_code=201)
async def group_create_target(body: GroupTargetBody, session: AsyncSession = Depends(provide_session),
                              principal: PrincipalContext = Depends(require_principal)):
    """制定集团目标（owner_type=1，tenant_id=集团账户）。"""
    await _require_group_manager(principal)
    try:
        row = await perf.create_target(session, principal, owner_type=1, owner_id=principal.tenant_id, **body.model_dump())
        await session.commit()
    except perf.PerfError as exc:
        raise _err(exc) from exc
    return {"code": "OK", "data": {"id": str(row.id), "status": row.status}}


@router.get("/group/targets")
async def group_target_tree(period: str, session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    """集团目标树与跨租户达成（实际值经集团安全视图聚合，只汇总不下钻）。"""
    await _require_group_manager(principal)
    try:
        return {"code": "OK", "data": await perf.target_tree(session, principal, period)}
    except perf.PerfError as exc:
        raise _err(exc) from exc


class DispatchItem(BaseModel):
    target_tenant_id: int
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)


class DispatchBody(BaseModel):
    items: list[DispatchItem] = Field(min_length=1, max_length=200)


@router.post("/group/targets/{parent_id}/dispatch")
async def group_dispatch(parent_id: int, body: DispatchBody, session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """分解到子公司：集团侧落子目标 + 子公司租户落只读镜像（SECURITY DEFINER）；Σ下级 ≥ 上级。"""
    await _require_group_manager(principal)
    try:
        data = await perf.dispatch(session, principal, parent_id,
                                   [{"target_tenant_id": it.target_tenant_id, "amount": it.amount} for it in body.items])
        await session.commit()
    except perf.PerfError as exc:
        raise _err(exc) from exc
    return {"code": "OK", "data": data}


# ── P25 考核表 ────────────────────────────────────────────────────────────

class AssessmentItem(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    weight: Decimal = Field(gt=0, max_digits=5, decimal_places=2)


class AssessmentBody(BaseModel):
    period: str = Field(max_length=7)
    user_id: int
    items: list[AssessmentItem] = Field(min_length=1, max_length=20)


@router.post("/assessments", status_code=201)
async def create_assessment(body: AssessmentBody, session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    try:
        row = await perf.create_assessment(session, principal, body.period, body.user_id,
                                           [{"name": it.name, "weight": it.weight} for it in body.items])
        await session.commit()
    except perf.PerfError as exc:
        raise _err(exc) from exc
    return {"code": "OK", "data": {"id": str(row.id), "status": row.status}}


@router.get("/assessments")
async def list_assessments(period: str | None = None, session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    try:
        return {"code": "OK", "data": await perf.list_assessments(session, principal, period)}
    except perf.PerfError as exc:
        raise _err(exc) from exc


@router.get("/assessments/{assessment_id}")
async def assessment_detail(assessment_id: int, session: AsyncSession = Depends(provide_session),
                            principal: PrincipalContext = Depends(require_principal)):
    try:
        return {"code": "OK", "data": await perf.assessment_detail(session, principal, assessment_id)}
    except perf.PerfError as exc:
        raise _err(exc) from exc


class ScoresBody(BaseModel):
    scores: dict[str, Decimal] = Field(description="指标项 id → 分数 0–100")
    comment: str | None = Field(default=None, max_length=1000)


@router.post("/assessments/{assessment_id}/self")
async def assessment_self(assessment_id: int, body: ScoresBody, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """自评（仅被考核人本人）。"""
    try:
        row = await perf.self_score(session, principal, assessment_id,
                                    {int(k): v for k, v in body.scores.items()})
        await session.commit()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["指标项 id 须为数字"]}) from exc
    except perf.PerfError as exc:
        raise _err(exc) from exc
    return {"code": "OK", "data": {"id": str(row.id), "self_total": str(row.self_total), "status": row.status}}


@router.post("/assessments/{assessment_id}/score")
async def assessment_score(assessment_id: int, body: ScoresBody, session: AsyncSession = Depends(provide_session),
                           principal: PrincipalContext = Depends(require_principal)):
    """经理评分（本部门成员；加权总分由服务端计算）。"""
    try:
        row = await perf.manager_score(session, principal, assessment_id,
                                       {int(k): v for k, v in body.scores.items()}, body.comment)
        await session.commit()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["指标项 id 须为数字"]}) from exc
    except perf.PerfError as exc:
        raise _err(exc) from exc
    return {"code": "OK", "data": {"id": str(row.id), "manager_total": str(row.manager_total), "status": row.status}}


@router.post("/assessments/{assessment_id}/archive")
async def assessment_archive(assessment_id: int, session: AsyncSession = Depends(provide_session),
                             principal: PrincipalContext = Depends(require_principal)):
    try:
        row = await perf.archive_assessment(session, principal, assessment_id)
        await session.commit()
    except perf.PerfError as exc:
        raise _err(exc) from exc
    return {"code": "OK", "data": {"id": str(row.id), "status": row.status}}


# ── P35 报表中心 ──────────────────────────────────────────────────────────

REPORT_LABELS = {"funnel": "销售漏斗", "conversion": "商机转化率", "ranking": "业绩排行", "lead_source": "线索来源分析",
                 "activity": "跟进量统计", "receivables": "回款计划 vs 实际"}


@router.get("/reports")
async def reports_index(principal: PrincipalContext = Depends(require_principal)):
    return {"code": "OK", "data": [{"key": k, "name": n} for k, n in REPORT_LABELS.items()]}


@router.get("/reports/{key}")
async def report_view(key: str, period: str | None = None, session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """内置报表（按数据权限过滤；目标达成见 /targets/tree）。"""
    try:
        return {"code": "OK", "data": await perf.report(session, principal, key, period=period)}
    except perf.PerfError as exc:
        raise _err(exc) from exc


@router.get("/reports/{key}/export")
async def report_export(key: str, period: str | None = None,
                        x_confirm_token: str | None = Header(default=None, alias="X-Confirm-Token"),
                        _slot: None = Depends(require_export_slot),
                        session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """导出 Excel（有导出权限者：租户管理员/销售经理；行数 ≤ 200；导出动作进出域台账，PRD §5.8/§3.2）。

    SECURITY §4.2/§5.3：每租户并发导出 ≤2；所有导出产生 data_egress_event；24h 超过批量阈值
    时要求另一位租户管理员用 POST /security/egress/confirm 领取一次性确认令牌。
    """
    if principal.data_scope == 1 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "errors": ["报表导出权限仅限租户管理员/销售经理"]})
    try:
        data = await perf.report(session, principal, key, period=period)
        blob = perf.export_xlsx(key, data["columns"], data["rows"])
    except perf.PerfError as exc:
        raise _err(exc) from exc
    uid, uname = actor_of(principal)
    egress = await sec.record_egress(
        session, principal.tenant_id, actor_id=uid, actor_name=uname,
        action="report.export", object_type="report", object_id=key,
        row_count=len(data["rows"]), data_class=2, destination="download",
        detail={"period": period, "bytes": len(blob), "truncated": data.get("truncated")})
    if egress["requires_second_confirm"]:
        if not await sec.consume_egress_confirm(principal.tenant_id, "report.export",
                                                x_confirm_token or "", uid):
            await session.rollback()
            raise HTTPException(status_code=409, detail={
                "code": "EGRESS.SECOND_CONFIRM_REQUIRED",
                "message": "24h 导出量超过阈值，需另一位租户管理员先调用 POST /security/egress/confirm（scope=report.export）",
                "stats": egress})
    await audit_write(session, principal.tenant_id, category="REPORT", action="report.export",
                      actor_type=1, actor_id=uid, actor_name=uname, target_type="report",
                      target_id=key, after={"rows": len(data["rows"]), "period": period,
                                            "bytes": len(blob)})
    await session.commit()
    return Response(content=blob, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="report_{key}.xlsx"',
                             "X-Content-Type-Options": "nosniff",
                             "X-Egress-24h-Objects": str(egress["objects_24h"])})
