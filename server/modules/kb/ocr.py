"""图片/扫描件 OCR 执行体（I6；file-worker 任务，结果写 sys_file.scan_detail.ocr）。

OCR 在线程池里跑（RapidOCR/onnxruntime 为同步 CPU 计算），外层加时长上限——超时后任务以失败态
返回、worker 事件循环不被拖住（SECURITY §5.1 步骤 6：解析超时与内存上限，防解析型 DoS）。
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra import storage
from infra.ocr import OCR_MIN_CONFIDENCE, ocr_bytes
from modules.kb.models import SysFile

OCR_TIMEOUT_S = 300


async def run_ocr(session: AsyncSession, tenant_id: int, file_id: int) -> dict:
    """单文件 OCR：结果落 sf.scan_detail.ocr = {status: done|failed, text, confidence, low_confidence}。"""
    sf = (await session.execute(
        select(SysFile).where(SysFile.id == file_id, SysFile.tenant_id == tenant_id))).scalar_one_or_none()
    if sf is None:
        return {"ok": False, "reason": "file 不存在"}
    if sf.quarantined:
        return await _fail(session, sf, "隔离区文件不可解析（安全闸门）")
    raw = await asyncio.to_thread(storage.get_object_raw, sf.storage_key or f"local:{sf.storage_path}")
    if raw is None:
        return await _fail(session, sf, "原文不可读")

    name = sf.file_name or ""
    ext = name.rsplit(".", 1)[-1] if "." in name else (sf.mime or "").split("/")[-1]
    try:
        text, conf = await asyncio.wait_for(asyncio.to_thread(ocr_bytes, raw, ext), timeout=OCR_TIMEOUT_S)
    except TimeoutError:
        return await _fail(session, sf, f"OCR 超时（>{OCR_TIMEOUT_S}s）")
    except Exception as exc:  # 引擎缺失/渲染失败：记失败态，客户端可改走人工录入
        return await _fail(session, sf, f"OCR 失败：{exc}")

    ocr = {"status": "done", "text": text, "chars": len(text), "confidence": conf,
           "low_confidence": conf < OCR_MIN_CONFIDENCE or len(text) < 10,
           "time": datetime.now(UTC).isoformat()}
    sf.scan_detail = {**(sf.scan_detail or {}), "ocr": ocr}
    session.add(sf)
    return {"ok": True, "chars": len(text), "confidence": conf, "low_confidence": ocr["low_confidence"]}


async def _fail(session: AsyncSession, sf: SysFile, reason: str) -> dict:
    sf.scan_detail = {**(sf.scan_detail or {}), "ocr": {"status": "failed", "reason": reason[:300]}}
    session.add(sf)
    return {"ok": False, "reason": reason}
