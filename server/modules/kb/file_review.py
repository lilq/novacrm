"""隔离文件异步复检（I6；AI_SECURITY §5.1 步骤 4——ClamAV 同步闸超时后的复检路径）。"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.upload_gate import clamav_scan
from modules.kb.models import SysFile


async def recheck_file(session: AsyncSession, tenant_id: int, file_id: int) -> dict:
    """复检：clean → 解除隔离；infected → 保持隔离 + 通知；仍超时 → 保持 pending（下轮再试）。"""
    sf = (await session.execute(
        select(SysFile).where(SysFile.id == file_id, SysFile.tenant_id == tenant_id))).scalar_one_or_none()
    if sf is None:
        return {"ok": False, "reason": "file 不存在"}
    raw = None
    from infra import storage
    raw = storage.get_object_raw(sf.storage_key or f"local:{sf.storage_path}")
    if raw is None:
        return {"ok": False, "reason": "原文不可读"}
    status, detail = clamav_scan(raw)
    sf.scan_time = datetime.now(UTC)
    sf.scan_detail = {**(sf.scan_detail or {}), "recheck": detail}
    if status == "clean":
        sf.scan_status, sf.quarantined = "clean", 0
    elif status == "infected":
        sf.scan_status, sf.quarantined = "infected", 1
    else:
        sf.scan_status = "pending"  # 下轮再复检（巡检消费 scan_status=error/pending）
    session.add(sf)
    return {"ok": True, "scan_status": sf.scan_status, "detail": detail}
