"""文件异步复检与任务终态（I6；AI_SECURITY §5.1 步骤 4——ClamAV 同步闸超时/未扫描后的复检路径）。

哪些文件需要复检：所有 `scan_status=pending` 的文件——同步闸超时被隔离的，以及 dev 未配置 clamd
而放行待扫的。此前只有「已隔离」的才入队复检，未配置路径放行的文件标了 pending 却没有任何
后续扫描；复检再失败也写「下轮再试」而没有下一轮（I6 全量测试发现）。低频重试由 scheduler 的
retry_pending_scans 驱动（文件静置 10 分钟仍 pending/error 即再次入队）。
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra import storage
from infra.snowflake import new_id
from infra.upload_gate import clamav_db_stale, clamav_scan
from modules.kb.models import SysFile

RECHECK_MAX_ATTEMPTS = 10            # 连续失败至此数 → error（巡检口径；调度器仍会低频重试）
RECHECK_STALE_MIN = 10               # 复检间隔：刚入队的即时复检不被调度器重复捞取
_SYSTEM_ACTOR = (0, "file-worker")  # 复检由系统代理执行（actor_type=4）


async def recheck_file(session: AsyncSession, tenant_id: int, file_id: int) -> dict:
    """复检：clean → 解除隔离；infected → 隔离 + 通知 + 审计；仍失败 → 计次，满额转 error。"""
    sf = (await session.execute(
        select(SysFile).where(SysFile.id == file_id, SysFile.tenant_id == tenant_id))).scalar_one_or_none()
    if sf is None:
        return {"ok": False, "reason": "file 不存在"}
    was_infected = sf.scan_status == "infected"
    was_quarantined = bool(sf.quarantined)
    detail_new = dict(sf.scan_detail or {})
    attempts = int(detail_new.get("recheck_attempts") or 0)
    raw = await asyncio.to_thread(storage.get_object_raw, sf.storage_key or f"local:{sf.storage_path}")
    if raw is None:
        return await _still_unresolved(session, sf, detail_new, attempts, "原文不可读")
    status, detail = clamav_scan(raw)
    detail_new["recheck"] = detail
    sf.scan_time = datetime.now(UTC)
    if status == "clean":
        sf.scan_status, sf.quarantined = "clean", 0
        detail_new.pop("recheck_attempts", None)
        if clamav_db_stale():
            detail_new["virus_db_stale"] = True  # 扫描通过但库已过期：结果不可全信，巡检/告警消费
        if was_quarantined:
            await _audit(session, tenant_id, sf, "file.recheck.clean", {"scan": detail})
    elif status == "infected":
        sf.scan_status, sf.quarantined = "infected", 1
        detail_new.pop("recheck_attempts", None)
        if not was_infected:  # 首次命中：通知上传人 + 审计（与上传路径的隔离处置同一口径）
            await _notify(session, tenant_id, sf, f"病毒扫描命中：{detail}")
            await _audit(session, tenant_id, sf, "file.quarantine", {"reason": detail, "via": "recheck"})
    else:
        return await _still_unresolved(session, sf, detail_new, attempts, detail)
    sf.scan_detail = detail_new
    session.add(sf)
    return {"ok": True, "scan_status": sf.scan_status, "detail": detail, "attempts": attempts}


async def _still_unresolved(session: AsyncSession, sf: SysFile, detail_new: dict,
                            attempts: int, why: str) -> dict:
    """复检仍未出结论（clamd 超时/不可达、原文不可读）：计次；满额转 error。quarantined 位保持。"""
    attempts += 1
    detail_new["recheck_attempts"] = attempts
    sf.scan_time = datetime.now(UTC)
    sf.scan_status = "error" if attempts >= RECHECK_MAX_ATTEMPTS else "pending"
    sf.scan_detail = detail_new
    session.add(sf)
    return {"ok": False, "scan_status": sf.scan_status, "detail": why, "attempts": attempts}


async def mark_stage_failed(session: AsyncSession, tenant_id: int, file_id: int | str, reason: str) -> bool:
    """任务超时/异常后的终态：把 sys_file.scan_detail 里仍在 queued/running 的阶段置 failed。

    没有这一步时，`asyncio.timeout` 取消任务体后不会有人写状态——客户端轮询 GET /files/{id}
    永远看到「进行中」（I6 全量测试发现；此前注释声称「任务体自行落 failed 状态」，但取消路径到不了）。"""
    sf = (await session.execute(
        select(SysFile).where(SysFile.id == int(file_id), SysFile.tenant_id == tenant_id))).scalar_one_or_none()
    if sf is None:
        return False
    detail = dict(sf.scan_detail or {})
    changed = False
    for stage in ("ocr", "asr"):
        st = detail.get(stage)
        if isinstance(st, dict) and st.get("status") in ("queued", "running"):
            detail[stage] = {**st, "status": "failed", "reason": reason[:300]}
            changed = True
    if changed:
        sf.scan_detail = detail
        session.add(sf)
    return changed


def stale_scan_cutoff() -> datetime:
    """调度器判定「待复检且已静置」的时间界（复检间隔 RECHECK_STALE_MIN 分钟）。"""
    return datetime.now(UTC) - timedelta(minutes=RECHECK_STALE_MIN)


async def _notify(session: AsyncSession, tenant_id: int, sf: SysFile, reason: str) -> None:
    from modules.notification.service import notify

    try:
        await notify(session, tenant_id, int(sf.creator_id or 0), "system",
                     f"文件已隔离：{(sf.file_name or '')[:60]}", content=reason[:400],
                     ref={"obj_type": "sys_file", "obj_id": str(sf.id)},
                     actor=_SYSTEM_ACTOR)
    except Exception:  # noqa: S110
        pass  # 通知失败不阻断隔离（审计为准）


async def _audit(session: AsyncSession, tenant_id: int, sf: SysFile, action: str, after: dict) -> None:
    from modules.identity.models import SysAuditLog

    session.add(SysAuditLog(
        id=new_id(), tenant_id=tenant_id, category="FILE", actor_type=4,
        actor_id=_SYSTEM_ACTOR[0], actor_name=_SYSTEM_ACTOR[1], action=action,
        target_type="sys_file", target_id=str(sf.id), before=None, after=after))
