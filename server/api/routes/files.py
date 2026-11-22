"""统一文件入口（I6；AI_SECURITY §5.1 七步闸门：附件/标书/KB 导入/语音/OCR 名片）。

- POST /files：闸门 → 存储（S3 优先/本地兜底）→ sys_file（scan_status 口径）→ 隔离通知
- GET /files/{id}/url：预签名三档（5/15/60min，purpose 分级；本地模式返回受限下载地址）
- GET /files/{id}/content：受限下载（attachment + nosniff 头；本地模式或预签名失败兜底）
- 隔离区：quarantine 不静默丢弃——sys_file 保留 + 租户通知（不含文件内容）+ 审计。
"""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra import storage
from infra.db import provide_session
from infra.snowflake import new_id
from infra.upload_gate import GateResult, run_gate
from modules.identity.service import PrincipalContext
from modules.kb.models import SysFile

from ..deps import actor_of, require_principal

router = APIRouter(tags=["files"])

PURPOSE_LIMIT_NOTE = {
    "attach": "附件（≤50MB）", "tender": "标书/招标文件（≤200MB）",
    "kb": "知识文档（≤50MB）", "voice": "语音（≤50MB）", "ocr_card": "名片/拍照 OCR（≤50MB）",
}
ALLOWED_PURPOSE = set(PURPOSE_LIMIT_NOTE)


def _file_err(code: str, errors: list[str], status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "errors": errors})


async def _notify_quarantine(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                             file_id: int, file_name: str, reasons: list[str]) -> None:
    """隔离通知（不含文件内容——SECURITY §5.1 步骤 7）。"""
    from modules.notification.service import notify
    try:
        await notify(session, tenant_id, actor[0], "system",
                     f"文件已隔离：{file_name[:60]}",
                     content="；".join(reasons)[:400] or "未通过上传安全闸门",
                     ref={"obj_type": "sys_file", "obj_id": str(file_id)})
    except Exception:
        pass  # 通知失败不阻断隔离流程（审计为准）


async def _audit_file(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                      action: str, file_id: int, detail: dict) -> None:
    from modules.identity.models import SysAuditLog
    from infra.snowflake import new_id as _nid
    session.add(SysAuditLog(
        id=_nid(), tenant_id=tenant_id, category="FILE", actor_type=1,
        actor_id=actor[0], actor_name=actor[1], action=action,
        target_type="sys_file", target_id=file_id, before=None, after=detail))


@router.post("/files", status_code=201)
async def upload_file(purpose: str = Form("attach"),
                      file: UploadFile = File(...),
                      session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """统一上传入口（七步闸门）。purpose：attach/tender/kb/voice/ocr_card。"""
    if purpose not in ALLOWED_PURPOSE:
        raise _file_err("COMMON.INVALID", [f"非法 purpose={purpose}（{sorted(ALLOWED_PURPOSE)}）"])
    uid, uname = actor_of(principal)
    raw = await file.read()
    if not raw:
        raise _file_err("COMMON.INVALID", ["空文件"])

    # 七步闸门（①大小 ②三重判定 ③ZIP/PDF ④ClamAV 同步）
    gate: GateResult = run_gate(file.filename or "file.bin", file.content_type, raw, purpose)
    if gate.decision == "reject":
        await _audit_file(session, principal.tenant_id, (uid, uname), "file.reject", 0,
                          {"name": file.filename, "reasons": gate.reasons, "purpose": purpose})
        await session.commit()
        raise _file_err("FILE.REJECTED", gate.reasons)

    # ⑤ 落盘（S3 私有桶/本地兜底）+ sys_file
    file_id = new_id()
    key, sha = storage.put_object(principal.tenant_id, file_id, raw,
                                  purpose="tenant-upload", original_name=file.filename or "file.bin")
    quarantined = bool(gate.quarantined) or gate.decision == "quarantine"
    row = SysFile(
        id=file_id, tenant_id=principal.tenant_id,
        file_name=(file.filename or "file.bin")[:255], mime=file.content_type,
        size=len(raw), content_sha=sha, storage_path=key.removeprefix("local:"),
        creator_id=uid, creator_name=uname)
    row.storage_key = key
    row.purpose = purpose
    row.scan_status = gate.scan_status
    row.scan_time = datetime.now(UTC)
    row.scan_detail = gate.detail
    row.quarantined = 1 if quarantined else 0
    session.add(row)
    await session.flush()

    # ⑦ 隔离路径：不静默丢弃——保留记录 + 租户通知 + 审计
    if quarantined:
        await _notify_quarantine(session, principal.tenant_id, (uid, uname), file_id,
                                 file.filename or "file.bin", gate.reasons)
        await _audit_file(session, principal.tenant_id, (uid, uname), "file.quarantine", file_id,
                          {"reasons": gate.reasons, "scan_status": gate.scan_status})
    await session.commit()
    return {"code": "OK", "data": {
        "file_id": str(file_id), "size": len(raw), "doc_type": gate.doc_type,
        "scan_status": gate.scan_status, "quarantined": quarantined,
        "reasons": gate.reasons, "storage": key.split("/", 1)[0],
    }}


async def _load_own_file(session: AsyncSession, tenant_id: int, file_id: int) -> SysFile:
    row = (await session.execute(
        select(SysFile).where(SysFile.id == file_id, SysFile.tenant_id == tenant_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    return row


@router.get("/files/{file_id}/url")
async def file_url(file_id: int, tier: str = "default",
                   session: AsyncSession = Depends(provide_session),
                   principal: PrincipalContext = Depends(require_principal)):
    """预签名下载（5/15/60min 三档；语音回放 60min 用 tier=voice）。"""
    row = await _load_own_file(session, principal.tenant_id, file_id)
    if row.quarantined:
        raise _file_err("FILE.QUARANTINED", ["隔离区文件不可下载（安全闸门）"], status=403)
    url = storage.presign_get(row.storage_key or f"local:{row.storage_path}", tier)
    if url is None:  # 本地模式 → 受限下载路由（同样过鉴权）
        url = f"/api/v1/files/{file_id}/content?tier={tier}"
    return {"code": "OK", "data": {"url": url, "expires_in": storage.PRESIGN_TTL.get(tier, 300)}}


@router.get("/files/{file_id}/content")
async def file_content(file_id: int,
                       session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """受限下载（attachment + nosniff；本地模式兜底）。"""
    from fastapi import Response
    row = await _load_own_file(session, principal.tenant_id, file_id)
    if row.quarantined:
        raise _file_err("FILE.QUARANTINED", ["隔离区文件不可下载（安全闸门）"], status=403)
    raw = storage.get_object_raw(row.storage_key or f"local:{row.storage_path}")
    if raw is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    safe = (row.file_name or "file.bin").replace('"', "'")
    return Response(
        content=raw, media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{safe}"',
                 "X-Content-Type-Options": "nosniff"})


@router.post("/ai/voice/transcribe", status_code=202)
async def transcribe(body_doc: dict, session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """语音转写触发（I6）：purpose=voice 的 file_id 入 file-worker 队列（挂 ref 可选）。"""
    file_id = int(body_doc.get("file_id") or 0)
    ref_type, ref_id = body_doc.get("ref_type"), body_doc.get("ref_id")
    if not file_id:
        raise _file_err("COMMON.INVALID", ["file_id 必填"])
    row = await _load_own_file(session, principal.tenant_id, file_id)
    if row.purpose != "voice":
        raise _file_err("COMMON.INVALID", [f"file purpose={row.purpose} ≠ voice"])
    if row.quarantined:
        raise _file_err("FILE.QUARANTINED", ["隔离区文件不可转写"], status=403)
    from worker.main import transcribe_voice
    await transcribe_voice.kiq(principal.tenant_id, str(file_id), ref_type, ref_id)
    return {"code": "OK", "data": {"queued": True, "file_id": str(file_id)}}
