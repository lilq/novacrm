"""外勤轨迹服务（I7；PRD §5.5 规则 3 + 〔R39〕；TECH §4.6〔T15〕）。

- 采集前置：sys_membership.track_consent_at 非空且版本等于当前同意版本（单独同意，不得与隐私政策一揽子合并）；
  未同意服务端拒收（TRACK.CONSENT_REQUIRED）；撤回即停采并删除本人已采集轨迹
- 精度 ≤50m：上报坐标一律对齐到 50m 网格后再落库（服务端强制，不信任客户端自报精度）
- 查看按数据权限：本人看本人；经理/管理员（data_scope≠1）可看下属；实时位置看板默认关闭（v1 不提供）
- 保留 90 天：按日分区、到期 DROP PARTITION（scheduler 调 fn_track_partition_manage），不逐行 DELETE
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.config import get_settings
from infra.snowflake import new_id
from modules.identity.models import SysAuditLog, SysDept, SysMembership, SysUser
from modules.identity.service import PrincipalContext
from .models import CrmLocationTrack

CONSENT_VERSION = "track-v1"     # 「行踪轨迹」单独同意的条款版本；条款变更须升版 → 旧同意失效、重新取得
GRID_DEG = Decimal("0.00045")    # ≈50m 网格（经度方向随纬度变化，取中纬度保守值）
ACCURACY_CAP_M = 50
MAX_POINTS_PER_BATCH = 500
RETENTION_DAYS = 90
MAX_DAY_POINTS = 5000


class TrackError(Exception):
    def __init__(self, msg: str, code: str = "TRACK.INVALID") -> None:
        super().__init__(msg)
        self.code = code


def coarsen(value: float) -> Decimal:
    """对齐到 50m 网格：服务端强制执行，落库坐标精度不优于 50m（敏感个人信息最小化）。"""
    v = Decimal(str(value))
    return ((v / GRID_DEG).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * GRID_DEG).quantize(Decimal("0.000001"))


def consented(ms: SysMembership | None) -> bool:
    return bool(ms and ms.track_consent_at is not None and ms.track_consent_version == CONSENT_VERSION)


async def _membership(session: AsyncSession, tenant_id: int, membership_id: int) -> SysMembership | None:
    return (await session.execute(select(SysMembership).where(
        SysMembership.id == membership_id, SysMembership.tenant_id == tenant_id,
        SysMembership.deleted_at.is_(None)))).scalar_one_or_none()


def _audit(session: AsyncSession, p: PrincipalContext, action: str, target_id, after: dict) -> None:
    session.add(SysAuditLog(id=new_id(), tenant_id=p.tenant_id, category="TRACK", actor_type=1,
                            actor_id=p.user_id, actor_name=p.realname or f"成员{p.user_id}", action=action,
                            target_type="sys_membership", target_id=str(target_id), after=after))


async def set_consent(session: AsyncSession, p: PrincipalContext, agree: bool) -> dict:
    """同意/撤回轨迹采集（单独同意）。撤回：停采 + 删除本人已采集轨迹 + 审计。"""
    ms = await _membership(session, p.tenant_id, p.membership_id)
    if ms is None:
        raise TrackError("成员关系不存在", "TRACK.NO_MEMBERSHIP")
    if agree:
        ms.track_consent_at, ms.track_consent_version = datetime.now(UTC), CONSENT_VERSION
        _audit(session, p, "track.consent.grant", ms.id, {"version": CONSENT_VERSION})
    else:
        ms.track_consent_at, ms.track_consent_version = None, None
        await session.execute(delete(CrmLocationTrack).where(
            CrmLocationTrack.tenant_id == p.tenant_id, CrmLocationTrack.membership_id == ms.id))
        _audit(session, p, "track.consent.withdraw", ms.id, {})
    return {"consented": agree, "consent_version": CONSENT_VERSION if agree else None,
            "consent_at": ms.track_consent_at, "retention_days": RETENTION_DAYS}


async def upload(session: AsyncSession, p: PrincipalContext, points: list[dict]) -> dict:
    """批量上报（APP 工作时段内低频上报；默认每 5 分钟一批）。"""
    ms = await _membership(session, p.tenant_id, p.membership_id)
    if not consented(ms):
        raise TrackError("未取得行踪轨迹的单独同意，服务端拒收（PRD §5.5 / 〔R39〕）", "TRACK.CONSENT_REQUIRED")
    if not points or len(points) > MAX_POINTS_PER_BATCH:
        raise TrackError(f"单批 1–{MAX_POINTS_PER_BATCH} 个点", "TRACK.INVALID")
    now = datetime.now(UTC)
    biz_tz = ZoneInfo(get_settings().timezone)  # 轨迹日期按部署的业务时区取「当地日」
    today = now.astimezone(biz_tz).date()
    rows, rejected = [], 0
    for pt in points:
        try:
            lat, lng = float(pt["lat"]), float(pt["lng"])
        except (KeyError, TypeError, ValueError):
            rejected += 1
            continue
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            rejected += 1
            continue
        raw_at = pt.get("at") or pt.get("collected_at")
        try:
            at = datetime.fromisoformat(str(raw_at).replace("Z", "+00:00")) if raw_at else now
            if at.tzinfo is None:
                at = at.replace(tzinfo=UTC)
        except ValueError:
            at = now
        if at > now + timedelta(minutes=10):  # 设备时间明显超前：按服务端时间
            at = now
        # 轨迹日期一律换算到业务时区再取日：采信的设备时间自带偏移（如 +08:00），改用服务端时间时却是 UTC——
        # 直接取 at.date() 会让本地 00:00–08:00 的点落到前一天，同一时刻因时间来源不同而归入不同的轨迹日
        track_date = at.astimezone(biz_tz).date()
        if track_date < today - timedelta(days=RETENTION_DAYS):
            rejected += 1  # 超出保留窗口的点不入库（入库也只会被清理）
            continue
        try:
            speed = Decimal(str(pt.get("speed"))) if pt.get("speed") is not None else None
        except Exception:
            speed = None
        try:
            acc = min(max(int(pt.get("accuracy_m") or ACCURACY_CAP_M), 1), 9999)
        except (TypeError, ValueError):
            acc = ACCURACY_CAP_M
        rows.append({
            "id": new_id(), "tenant_id": p.tenant_id, "membership_id": ms.id, "track_date": track_date,
            "lat": coarsen(lat), "lng": coarsen(lng), "accuracy_m": acc, "speed": speed, "source": 1,
            "collected_at": at, "gmt_create_time": now, "creator_id": p.user_id,
            "creator_name": p.realname or f"成员{p.user_id}",
        })
    if rows:
        await session.execute(CrmLocationTrack.__table__.insert(), rows)
        _audit(session, p, "track.upload", ms.id, {"accepted": len(rows), "rejected": rejected})
    return {"accepted": len(rows), "rejected": rejected}


async def daily(session: AsyncSession, p: PrincipalContext, day: date, membership_id: int | None) -> dict:
    """某成员某日轨迹（本人；经理/管理员可指定下属 membership_id）。"""
    target = membership_id or p.membership_id
    if target != p.membership_id and p.data_scope == 1:
        raise TrackError("仅本人或经理/管理员可查看轨迹", "TRACK.PERM_DENIED")
    rows = (await session.execute(
        select(CrmLocationTrack.lat, CrmLocationTrack.lng, CrmLocationTrack.accuracy_m,
               CrmLocationTrack.collected_at)
        .where(CrmLocationTrack.tenant_id == p.tenant_id, CrmLocationTrack.membership_id == target,
               CrmLocationTrack.track_date == day)
        .order_by(CrmLocationTrack.collected_at).limit(MAX_DAY_POINTS))).all()
    return {"membership_id": str(target), "date": day.isoformat(), "count": len(rows),
            "points": [{"lat": float(a), "lng": float(b), "accuracy_m": c, "at": d} for a, b, c, d in rows]}


async def members(session: AsyncSession, p: PrincipalContext, day: date) -> list[dict]:
    """经理轨迹看板（P22 经理视图）：当日有点位的成员清单、点位数与同意状态。

    数据范围：全租户（scope=3）看全员；本部门及以下（scope=2）按部门物化路径前缀裁剪——路径匹配须
    精确到段（'/1/5' 不能误匹配 '/1/50'）。未同意的成员不出现（既无点位也不展示其同意状态）。"""
    if p.data_scope == 1:
        raise TrackError("仅经理/管理员可查看下属轨迹", "TRACK.PERM_DENIED")
    conds = [SysMembership.tenant_id == p.tenant_id, SysMembership.status == 1,
             SysMembership.deleted_at.is_(None)]
    if p.data_scope == 2 and p.dept_path not in ("", "/"):
        conds.append(or_(SysDept.path == p.dept_path, SysDept.path.like(p.dept_path + "/%")))
    ms_rows = (await session.execute(
        select(SysMembership, SysDept.path, SysUser.realname)
        .join(SysDept, SysDept.id == SysMembership.dept_id, isouter=True)
        .join(SysUser, SysUser.id == SysMembership.user_id)
        .where(*conds))).all()
    counts = dict((await session.execute(
        select(CrmLocationTrack.membership_id, func.count())
        .where(CrmLocationTrack.tenant_id == p.tenant_id, CrmLocationTrack.track_date == day)
        .group_by(CrmLocationTrack.membership_id))).all())
    out = [{"membership_id": str(ms.id), "user_id": str(ms.user_id), "realname": realname or "",
            "consented": consented(ms), "points": int(counts.get(ms.id, 0))}
           for ms, _path, realname in ms_rows if counts.get(ms.id) is not None]
    return sorted(out, key=lambda x: -x["points"])


async def status(session: AsyncSession, p: PrincipalContext) -> dict:
    ms = await _membership(session, p.tenant_id, p.membership_id)
    return {"consented": consented(ms), "consent_version": CONSENT_VERSION,
            "consent_at": ms.track_consent_at if ms else None,
            "granted_version": ms.track_consent_version if ms else None,
            "retention_days": RETENTION_DAYS, "accuracy_m": ACCURACY_CAP_M}
