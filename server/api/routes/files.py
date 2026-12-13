"""统一文件入口（I6；AI_SECURITY §5.1 七步闸门：附件/标书/KB 导入/语音/OCR 名片）。

- POST /files：闸门 → 存储（S3 优先/本地兜底）→ sys_file（scan_status 口径）→ 隔离通知 + 异步复检
- GET /files/{id}：元数据（扫描状态 / OCR 文本 / 转写纪要——客户端轮询解析结果）
- GET /files/{id}/url：预签名三档（5/15/60min，purpose 分级；本地模式返回受限下载地址）
- GET /files/{id}/content：受限下载（attachment + nosniff 头；本地模式或预签名失败兜底）
- POST /ai/voice/transcribe：语音转写入队（ff_asr 门控；执行体在 file-worker）
- POST /ai/ocr：图片/扫描件 OCR 入队（执行体在 file-worker）
- 隔离区：quarantine 不静默丢弃——sys_file 保留 + 租户通知（不含文件内容）+ 审计。
"""
from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra import file_ticket, storage
from infra.db import bind_tenant, provide_session
from infra.ocr import strip_exif
from infra.snowflake import new_id
from infra.upload_gate import GateResult, check_size, run_gate
from modules.identity.service import PrincipalContext
from modules.kb.models import SysFile
from modules.security import service as sec

from ..deps import actor_of, optional_principal, require_principal

# 上传并发闸（2026-12 内存修复）：大文件整包读入 + ZIP 解压都在内存，不限并发会 OOM。
_UPLOAD_SEM = asyncio.Semaphore(int(os.environ.get("NOVA_UPLOAD_CONCURRENCY", "4")))

router = APIRouter(tags=["files"])

PURPOSE_LIMIT_NOTE = {
    "attach": "附件（≤50MB）", "tender": "标书/招标文件（≤200MB）",
    "kb": "知识文档（≤50MB）", "voice": "语音（≤50MB）", "ocr_card": "名片/拍照 OCR（≤50MB）",
    "import": "线索导入（xlsx/csv，≤50MB）",
}
ALLOWED_PURPOSE = set(PURPOSE_LIMIT_NOTE)
# 语音纪要可挂接的业务对象（TECH §4.8 activity_type：1线索/2客户/3商机；visit 由拜访关联对象推导）
VOICE_REF_TYPES = ("opp", "customer", "lead", "visit")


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
    except Exception:  # noqa: S110
        pass  # 通知失败不阻断隔离流程（审计为准）


async def _audit_file(session: AsyncSession, tenant_id: int, actor: tuple[int, str],
                      action: str, file_id: int, detail: dict) -> None:
    from infra.snowflake import new_id as _nid
    from modules.identity.models import SysAuditLog
    session.add(SysAuditLog(
        id=_nid(), tenant_id=tenant_id, category="FILE", actor_type=1,
        actor_id=actor[0], actor_name=actor[1], action=action,
        target_type="sys_file", target_id=file_id, before=None, after=detail))


@router.post("/files", status_code=201)
async def upload_file(purpose: str = Form("attach"),
                      file: UploadFile = File(...),
                      ref_type: str | None = Form(default=None),
                      ref_id: str | None = Form(default=None),
                      session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """统一上传入口（七步闸门）。purpose：attach/tender/kb/voice/ocr_card/import。

    ref_type/ref_id（可选）：关联对象（如 opp/customer/lead），仅记入 scan_detail 供追溯，
    下载鉴权仍以租户为边界。闸门与落盘均为阻塞调用（ClamAV ≤10s、boto3 同步 SDK），
    必须放线程池——此前直接在事件循环里调，扫描期间整个 API 进程的所有请求都被挂起。
    """
    if purpose not in ALLOWED_PURPOSE:
        raise _file_err("COMMON.INVALID", [f"非法 purpose={purpose}（{sorted(ALLOWED_PURPOSE)}）"])
    uid, uname = actor_of(principal)
    name = file.filename or "file.bin"
    mime = file.content_type
    # 先按声明大小快速拒绝，避免为超限文件分配整块内存（file.size 由 Starlette 填充）
    if file.size is not None:
        issues = check_size(int(file.size), purpose)
        if issues:
            raise _file_err("FILE.REJECTED", issues)
    file_id = new_id()

    # 整包读取 + ZIP 解压 + 落盘都吃内存：限制并发，避免多上传把 API 进程顶到 OOM。
    async with _UPLOAD_SEM:
        raw = await file.read()
        if not raw:
            raise _file_err("COMMON.INVALID", ["空文件"])

        # 七步闸门（①大小 ②三重判定+用途×类型 ③ZIP/PDF ④ClamAV 同步）
        gate: GateResult = await run_in_threadpool(run_gate, name, mime, raw, purpose)
        if gate.decision == "reject":
            await _audit_file(session, principal.tenant_id, (uid, uname), "file.reject", 0,
                              {"name": name, "reasons": gate.reasons, "purpose": purpose})
            await session.commit()
            raise _file_err("FILE.REJECTED", gate.reasons)

        # ⑤ 落盘（S3 私有桶/本地兜底）+ sys_file
        # 拍照建档入口先剥 EXIF/GPS（TECH §1.2bis 图像元数据处理）：手机照片的定位与设备信息
        # 不随名片/文件照片进桶（PRD 轨迹最小化同向）。无 EXIF 的图原样放行，不做有损重编码。
        if purpose == "ocr_card" and gate.doc_type in ("png", "jpg", "jpeg"):
            stripped = await run_in_threadpool(strip_exif, raw, gate.doc_type)
            if stripped is not raw:  # 被重编码为 JPEG：内容类型与扩展名同步，避免自造「类型不一致」
                raw, mime = stripped, "image/jpeg"
                if name.lower().endswith(".png"):
                    name = name[:-4] + ".jpg"
        key, sha = await run_in_threadpool(
            storage.put_object, principal.tenant_id, file_id, raw,
            purpose="tenant-upload", original_name=name)
    quarantined = bool(gate.quarantined) or gate.decision == "quarantine"
    row = SysFile(
        id=file_id, tenant_id=principal.tenant_id,
        file_name=name[:255], mime=mime,
        size=len(raw), content_sha=sha, storage_path=key.removeprefix("local:"),
        creator_id=uid, creator_name=uname)
    row.storage_key = key
    row.purpose = purpose
    row.scan_status = gate.scan_status
    row.scan_time = datetime.now(UTC)
    detail = dict(gate.detail)
    if ref_type and ref_id:
        detail["ref"] = {"type": ref_type[:32], "id": str(ref_id)[:64]}
    row.scan_detail = detail
    row.quarantined = 1 if quarantined else 0
    session.add(row)
    await session.flush()

    # ⑦ 隔离路径：不静默丢弃——保留记录 + 租户通知 + 审计 + 安全事件台账（§8.2 SEC-P2）
    if quarantined:
        await _notify_quarantine(session, principal.tenant_id, (uid, uname), file_id, name, gate.reasons)
        await _audit_file(session, principal.tenant_id, (uid, uname), "file.quarantine", file_id,
                          {"reasons": gate.reasons, "scan_status": gate.scan_status})
        await sec.record_security_event(
            session, principal.tenant_id, severity="SEC-P2", category="file.malware",
            title=f"上传文件命中安全闸门：{name[:80]}",
            detail={"file_id": str(file_id), "scan_status": gate.scan_status,
                    "reasons": gate.reasons[:10], "purpose": purpose},
            source="upload_gate", actor_id=uid, actor_name=uname)
    await session.commit()

    # 扫描未完成（超时隔离 / dev 未配置 clamd 的 pending）→ 异步复检：clean 即解除隔离。
    # 此前 recheck_quarantined 任务只有定义、没有任何调用点——超时隔离的文件会永久滞留隔离区。
    # 入队放在 commit 之后：任务执行体要读 sys_file 行，先入队会读到未提交/已回滚的状态。
    # 待扫（pending）一律入队，不限于已隔离的：未配置 clamd 而放行的文件此前标了「待复检」却
    # 没有任何后续扫描——带毒附件可下载可解析（I6 全量测试发现）。复检在配了 clamd 的 file-worker 执行。
    if gate.scan_status == "pending":
        from worker.main import recheck_quarantined
        await recheck_quarantined.kiq(principal.tenant_id, str(file_id))
    return {"code": "OK", "data": {
        "file_id": str(file_id), "file_name": name[:255], "size": len(raw), "doc_type": gate.doc_type,
        "scan_status": gate.scan_status, "quarantined": quarantined,
        "reasons": gate.reasons, "storage": key.split("/", 1)[0],
    }}


async def _load_file(session: AsyncSession, tenant_id: int, file_id: int) -> SysFile:
    row = (await session.execute(
        select(SysFile).where(SysFile.id == file_id, SysFile.tenant_id == tenant_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    return row


def _file_dto(row: SysFile) -> dict:
    """文件元数据：扫描状态 + 解析产物（OCR 文本 / 语音纪要）——客户端据此轮询异步结果。"""
    detail = row.scan_detail or {}
    return {
        "id": str(row.id), "file_name": row.file_name, "mime": row.mime, "size": row.size,
        "purpose": row.purpose, "scan_status": row.scan_status, "quarantined": bool(row.quarantined),
        "scan_time": row.scan_time, "time": row.gmt_create_time,
        "ocr": detail.get("ocr"), "asr": detail.get("asr"), "note": detail.get("note"),
        "parse": detail.get("parse"),
    }


@router.get("/files/{file_id}")
async def file_meta(file_id: int, session: AsyncSession = Depends(provide_session),
                    principal: PrincipalContext = Depends(require_principal)):
    """文件元数据（P21/P26/P33：上传后轮询 OCR / 转写结果）。"""
    row = await _load_file(session, principal.tenant_id, file_id)
    return {"code": "OK", "data": _file_dto(row)}


@router.get("/files/{file_id}/url")
async def file_url(file_id: int, tier: str = "default",
                   session: AsyncSession = Depends(provide_session),
                   principal: PrincipalContext = Depends(require_principal)):
    """签发下载 ticket（AI_SECURITY §5.2）：5/15/60min 三档，绑定 tenant+file+当前 acl_epoch。

    不再返回 S3 直签 URL——直签在权限收回后仍会在 TTL 内可下载；ticket 每次下载都复核
    当前权限纪元，成员/角色变更后旧链接立即失效。
    """
    if tier not in storage.PRESIGN_TTL:
        raise _file_err("COMMON.INVALID", [f"非法 tier={tier}（{sorted(storage.PRESIGN_TTL)}）"])
    row = await _load_file(session, principal.tenant_id, file_id)
    if row.quarantined:
        raise _file_err("FILE.QUARANTINED", ["隔离区文件不可下载（安全闸门）"], status=403)
    epoch = await sec.tenant_acl_epoch(session, principal.tenant_id)
    token = file_ticket.issue_ticket(principal.tenant_id, file_id, epoch, tier=tier)
    uid, uname = actor_of(principal)
    egress = await sec.record_egress(
        session, principal.tenant_id, actor_id=uid, actor_name=uname, action="file.url",
        object_type="file", object_id=str(file_id), destination="download",
        detail={"tier": tier, "purpose": row.purpose})
    await session.commit()
    return {"code": "OK", "data": {
        "url": f"/api/v1/files/{file_id}/content?ticket={token}",
        "expires_in": storage.PRESIGN_TTL[tier], "egress": egress}}


@router.get("/files/{file_id}/content")
async def file_content(file_id: int, ticket: str | None = Query(default=None, max_length=2048),
                       session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext | None = Depends(optional_principal)):
    """受限下载（attachment + nosniff）：ticket 或 Bearer 二选一，ticket 需通过权限纪元复核。"""
    from urllib.parse import quote

    actor_id, actor_name = None, "ticket"
    if ticket:
        payload = file_ticket.peek_ticket(ticket)
        if payload is None:
            raise _file_err("FILE.TICKET_INVALID", ["下载凭据无效或已被篡改"], status=403)
        tenant_id = int(payload.get("t", 0))
        await bind_tenant(session, tenant_id)  # ticket 路径可能没有 Bearer：显式绑定租户 GUC
        epoch = await sec.tenant_acl_epoch(session, tenant_id)
        if not file_ticket.verify_ticket(ticket, tenant_id=tenant_id, file_id=file_id, acl_epoch=epoch):
            # 过期/换租户/换文件/权限纪元已变——统一拒绝，不区分原因（防探测）
            raise _file_err("FILE.TICKET_INVALID", ["下载凭据已失效（权限变更或已过期）"], status=403)
        # 敏感对象（tier=export）一次性：同一 ticket 第二次下载即失效（§5.2）
        if payload.get("o") and not await file_ticket.consume_one_time(ticket):
            raise _file_err("FILE.TICKET_INVALID", ["下载凭据已使用（一次性）"], status=403)
    elif principal is not None:
        tenant_id = principal.tenant_id
        actor_id, actor_name = actor_of(principal)
    else:
        raise HTTPException(status_code=401, detail={"code": "AUTH.UNAUTHENTICATED"})

    row = await _load_file(session, tenant_id, file_id)
    if row.quarantined:
        raise _file_err("FILE.QUARANTINED", ["隔离区文件不可下载（安全闸门）"], status=403)
    key = row.storage_key or f"local:{row.storage_path}"
    if not await run_in_threadpool(storage.object_exists, key):
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    egress = await sec.record_egress(
        session, tenant_id, actor_id=actor_id, actor_name=actor_name, action="file.download",
        object_type="file", object_id=str(file_id), destination="download",
        detail={"purpose": row.purpose, "via": "ticket" if ticket else "bearer"})
    await session.commit()
    # RFC 5987：中文文件名走 filename*（HTTP 头仅 latin-1）；ASCII fallback 兼容旧客户端
    name = (row.file_name or "file.bin").replace('"', "'").replace("\r", " ").replace("\n", " ")
    ascii_fb = name.encode("ascii", "ignore").decode() or "download.bin"
    # 流式响应：大文件不再整包读入 API 进程内存（此前 get_object_raw 会把整个对象载入）
    return StreamingResponse(
        storage.iter_object(key), media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename=\"{ascii_fb}\"; filename*=UTF-8''{quote(name)}",
                 "X-Content-Type-Options": "nosniff",
                 "X-Egress-24h-Objects": str(egress["objects_24h"])})


class TranscribeBody(BaseModel):
    """file_id 用字符串承载：雪花 ID 在 JS 侧超 Number.MAX_SAFE_INTEGER，双端 bigint 一律按字符串传。"""

    file_id: str = Field(min_length=1, max_length=32)
    ref_type: str | None = Field(default=None, pattern=f"^({'|'.join(VOICE_REF_TYPES)})$")
    ref_id: str | None = Field(default=None, max_length=32)


async def _load_actionable_file(session: AsyncSession, principal: PrincipalContext,
                                file_id: str, purposes: tuple[str, ...], action: str) -> SysFile:
    """解析/转写类动作的前置：数字 ID、同租户、用途相符、未隔离。非法入参返回 422 而非裸 500。"""
    if not file_id.isdigit():
        raise _file_err("COMMON.INVALID", [f"file_id 非法：{file_id!r}（须为数字 ID 字符串）"])
    row = await _load_file(session, principal.tenant_id, int(file_id))
    if row.purpose not in purposes:
        raise _file_err("COMMON.INVALID", [
            f"文件用途 purpose={row.purpose} 不支持{action}（需上传为 purpose ∈ {sorted(purposes)}）"])
    if row.quarantined:
        raise _file_err("FILE.QUARANTINED", [f"隔离区文件不可{action}（安全闸门）"], status=403)
    return row


@router.post("/ai/voice/transcribe", status_code=202)
async def transcribe(body: TranscribeBody, session: AsyncSession = Depends(provide_session),
                     principal: PrincipalContext = Depends(require_principal)):
    """语音转写触发（I6）：purpose=voice 的 file_id 入 file-worker 队列（挂 ref 可选）。

    ff_asr 门控（附录 D：I6 语音转写默认关——DoD「新能力有 feature flag，默认关闭」）。
    此前入参是裸 dict：file_id 非数字 → int() 抛 ValueError → 500；ref_type 任意字符串直达任务体。
    """
    from .flags import is_flag_on
    if not await is_flag_on(principal.tenant_id, "ff_asr"):
        raise HTTPException(status_code=403, detail={"code": "ASR.DISABLED",
                                                     "message": "语音转写未开启（ff_asr），请管理员在设置页开启"})
    if not await sec.has_consent(session, principal.user_id, "asr"):
        raise HTTPException(status_code=403, detail={
            "code": "CONSENT.REQUIRED",
            "message": "语音转写属个人信息处理，请先在「隐私与同意」中单独同意（asr）"})
    row = await _load_actionable_file(session, principal, body.file_id, ("voice",), "转写")
    if ((row.scan_detail or {}).get("note_done")):
        return {"code": "OK", "data": {"queued": False, "file_id": str(row.id), "replayed": True}}  # 幂等重放
    from worker.main import transcribe_voice
    if not await _try_enqueue(transcribe_voice.kiq(principal.tenant_id, str(row.id), body.ref_type, body.ref_id)):
        raise _queue_down()
    return {"code": "OK", "data": {"queued": True, "file_id": str(row.id)}}


async def _try_enqueue(coro) -> bool:
    """任务入队（Valkey 不可达 → False，由调用方给可重试的 503，而不是 500）。"""
    try:
        await coro
        return True
    except Exception as exc:  # noqa: BLE001 — 队列故障是可恢复的依赖故障，不是业务异常
        from infra.log import get_logger
        get_logger("files").error("task enqueue failed", error=str(exc))
        return False


def _queue_down() -> HTTPException:
    return HTTPException(status_code=503, detail={"code": "QUEUE.UNAVAILABLE",
                                                  "message": "任务队列暂不可用，请稍后重试"})


class OcrBody(BaseModel):
    file_id: str = Field(min_length=1, max_length=32)


# 可 OCR 的用途：名片/招标文件拍照，以及作为附件/标书上传的图片与扫描 PDF
OCR_PURPOSES = ("ocr_card", "attach", "tender")


@router.post("/ai/ocr", status_code=202)
async def ocr(body: OcrBody, session: AsyncSession = Depends(provide_session),
              principal: PrincipalContext = Depends(require_principal)):
    """图片/扫描件 OCR 入队（I6 APP 拍照建档：名片/招标文件照片 → 文本，结果经 GET /files/{id} 轮询）。

    只入队不解析：外部文件的 OCR 在 egress-deny 的 file-worker 内执行（SECURITY §5.1 步骤 6 解析隔离）。
    """
    if not await sec.has_consent(session, principal.user_id, "ocr"):
        raise HTTPException(status_code=403, detail={
            "code": "CONSENT.REQUIRED",
            "message": "OCR 属个人信息处理，请先在「隐私与同意」中单独同意（ocr）"})
    row = await _load_actionable_file(session, principal, body.file_id, OCR_PURPOSES, "OCR")
    if ((row.scan_detail or {}).get("ocr") or {}).get("status") == "done":
        return {"code": "OK", "data": {"queued": False, "file_id": str(row.id), "replayed": True}}
    row.scan_detail = {**(row.scan_detail or {}), "ocr": {"status": "queued"}}
    session.add(row)
    await session.commit()
    from worker.main import ocr_file
    if not await _try_enqueue(ocr_file.kiq(principal.tenant_id, str(row.id))):
        # 入队失败：把刚写的 queued 回滚为 failed——否则没有消费者，客户端会永远轮询到「排队中」
        row.scan_detail = {**(row.scan_detail or {}), "ocr": {"status": "failed", "reason": "任务入队失败（队列不可用），请重试"}}
        session.add(row)
        await session.commit()
        raise _queue_down()
    return {"code": "OK", "data": {"queued": True, "file_id": str(row.id)}}
