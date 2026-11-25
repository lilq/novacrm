"""知识库路由（I3：P37 知识库管理 + P02 问一问 + 批次 2 的 P38 待审区 / P39 出处与失效 / P40 反馈）。

上传入库：md/txt 文本 + PDF 文本层（扫描件 → 明确报错走 I6 OCR 链路）；
类型判定：扩展名 + MIME + 魔数三重一致（KB §4.2）；原文落盘 sys_file（v1 本地目录，ADR-032/033）。
开关口径（ADR-032 决策 4）：管理面（入库/审核/版本/失效）不受 ff_rag 管，问答面（检索/回原文/反馈）受管。
"""

from __future__ import annotations

import hashlib
import os
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from infra.config import get_settings
from infra.db import provide_session
from infra.snowflake import new_id
from modules.kb import service as kb
from modules.kb import answer as kb_answer
from ..deps import actor_of, require_principal
from modules.identity.service import PrincipalContext, kb_tokens

router = APIRouter(prefix="/kb", tags=["kb"])

# 三重类型判定（KB §4.2）：扩展名 + MIME + 魔数
ALLOWED = {
    "md": {"ext": {".md", ".markdown"}, "mime": {"text/markdown", "text/plain", "application/octet-stream"}},
    "txt": {"ext": {".txt"}, "mime": {"text/plain", "application/octet-stream"}},
    "pdf": {"ext": {".pdf"}, "mime": {"application/pdf", "application/octet-stream"}},
}
MAGIC = {b"%PDF": "pdf"}


def _kb_err(exc: kb.KbError | kb.KbNotFound | kb.KbRateLimit) -> HTTPException:
    """统一错误契约：KB.INVALID 422 / 不存在 404（IDOR 不可区分）/ 检索上限 429。"""
    if isinstance(exc, kb.KbNotFound):
        return HTTPException(status_code=404, detail={"code": exc.code, "errors": [str(exc)]})
    if isinstance(exc, kb.KbRateLimit):
        return HTTPException(status_code=429, detail={"code": exc.code, "errors": [str(exc)]},
                             headers={"Retry-After": "60"})
    return HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors})


async def _rag_on(principal: PrincipalContext) -> None:
    from .flags import is_flag_on

    if not await is_flag_on(principal.tenant_id, "ff_rag"):
        raise HTTPException(status_code=403, detail={"code": "KB.DISABLED",
                                                     "message": "知识问答未开启（ff_rag），请管理员在设置页开启"})


def _can_manage(principal: PrincipalContext, creator_id: int | None) -> bool:
    """文档管理权：创建人本人或管理员（org/flags 同款判定）。"""
    if principal.data_scope == 3 or "tenant_admin" in principal.roles:
        return True
    return creator_id is not None and creator_id == principal.user_id


def _detect_type(file_name: str, mime: str | None, head: bytes) -> str:
    dot = file_name.rfind(".")
    ext = file_name[dot:].lower() if dot >= 0 else ""
    for t, spec in ALLOWED.items():
        if ext in spec["ext"] and (mime is None or mime in spec["mime"] or mime == ""):
            for magic, mtype in MAGIC.items():
                if head.startswith(magic) and mtype != t:
                    raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID",
                        "errors": [f"文件内容与扩展名不一致（实际 {mtype}）——类型伪装拒绝（KB §4.2 三重判定）"]})
            return t
    raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID",
        "errors": [f"不支持的文件类型 {ext or mime}（v1：md/txt/pdf）"]})


def _store_original(tenant_id: int, file_name: str, raw: bytes) -> tuple[str, str]:
    """原文落盘（v1 本地目录，SeaweedFS 预签名随后续批次）；返回 (path, sha256)。"""
    settings = get_settings()
    sha = hashlib.sha256(raw).hexdigest()
    safe_name = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff._-]", "_", file_name)[:120] or "file"
    d = os.path.join(settings.upload_dir, str(tenant_id))
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{sha[:16]}_{safe_name}")
    with open(path, "wb") as f:
        f.write(raw)
    return path, sha


@router.post("/documents", status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    space_key: str = Form(...),
    title: str | None = Form(None),
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
):
    """上传知识文档：统一闸门（I6 §5.1「覆盖全部入口，不再只挂 KB 链路」）→ 解析 → 切分 → 嵌入
    → 入库（sha 幂等；同内容不重建；原文落 sys_file 带扫描状态）。

    此前 KB 有自己的类型/大小检查、绕过了七步闸门——「恶意文件的真实入口永远是没被想到的上传口」
    （N129）。扫描未完成（ClamAV 超时隔离）不入库：检索语料必须是已扫描文件。
    """
    from fastapi.concurrency import run_in_threadpool

    from infra.upload_gate import run_gate

    raw = await file.read()
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["文件过大（≤20MB，完整闸门 I6）"]})
    # 统一闸门（purpose=kb：md/txt/pdf/docx；类型伪装/ZIP炸弹/PDF脚本 同 /files 口径）
    gate = await run_in_threadpool(run_gate, file.filename or "file.bin", file.content_type, raw, "kb")
    if gate.decision == "reject":
        raise HTTPException(status_code=422, detail={"code": "FILE.REJECTED", "errors": gate.reasons})
    if gate.decision == "quarantine":
        raise HTTPException(status_code=422, detail={
            "code": "FILE.QUARANTINED",
            "errors": ["病毒扫描未完成（隔离待复检）——知识文档不入库，请稍后重试"]})
    doc_type = gate.doc_type
    if doc_type not in ("md", "txt", "pdf", "docx"):
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID",
            "errors": [f"不支持的文件类型 {doc_type}（v1：md/txt/pdf/docx）"]})
    from modules.kb.parser import ParseError, parse_content

    try:
        content = parse_content(doc_type, raw, file.filename or "")
    except ParseError as exc:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": [str(exc)]}) from exc
    title = (title or file.filename.rsplit(".", 1)[0] or "未命名文档")[:255]

    # 原文留存（sys_file 行 + 本地落盘；解析失败已在上方拒绝，不会留孤儿文件）
    from modules.kb.models import SysFile
    path, sha = _store_original(principal.tenant_id, file.filename or "file.bin", raw)
    file_id = new_id()
    uid, uname = actor_of(principal)
    sf = SysFile(id=file_id, tenant_id=principal.tenant_id, file_name=(file.filename or "file.bin")[:255],
                 mime=file.content_type, size=len(raw), content_sha=sha, storage_path=path,
                 creator_id=uid, creator_name=uname)
    sf.purpose = "kb"
    sf.scan_status = gate.scan_status
    sf.scan_detail = gate.detail
    session.add(sf)
    await session.flush()

    try:
        result = await kb.ingest_document(
            session, principal.tenant_id, actor_of(principal),
            space_key=space_key, title=title, content=content, doc_type=doc_type, file_id=file_id,
        )
    except kb.KbError as exc:
        await session.rollback()
        raise _kb_err(exc) from exc
    if gate.scan_status == "pending":
        # 待扫文件（dev 未配置 clamd 放行）入库后同样入队复检，与 /files 同口径：file-worker 持 clamd，
        # 命中即隔离原文。此前知识库上传的 pending 文件没有任何后续扫描。
        from worker.main import recheck_quarantined

        from .files import _try_enqueue
        await _try_enqueue(recheck_quarantined.kiq(principal.tenant_id, str(file_id)))  # ingest 内部已 commit
    return {"code": "OK", "data": {**result, "title": title, "doc_type": doc_type, "file_id": str(file_id),
                                   "scan_status": gate.scan_status}}


@router.post("/documents/text", status_code=201)
async def create_text_document(body: dict, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """直接提交文本入库（粘贴制度/方案片段场景）。"""
    space_key = body.get("space_key", "corp_manual")
    title = (body.get("title") or "未命名文档")[:255]
    content = (body.get("content") or "").strip()
    if len(content) < 30:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["内容过短（≥30 字符）"]})
    try:
        result = await kb.ingest_document(session, principal.tenant_id, actor_of(principal),
                                          space_key=space_key, title=title, content=content, doc_type="txt")
    except kb.KbError as exc:
        raise _kb_err(exc) from exc
    return {"code": "OK", "data": {**result, "title": title}}


@router.get("/documents")
async def list_documents(
    space_key: str | None = None,
    state: str | None = Query(default=None, description="批次2：state=proposed 即待审区视图（P38）"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
):
    """知识文档列表（P37/P38/P39 共用，service.list_documents 统一）。"""
    docs, total = await kb.list_documents(session, principal.tenant_id,
                                          space_key=space_key, state=state, page=page, page_size=page_size)
    return {"code": "OK", "total": total, "data": docs}


class ReviewBody(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    note: str | None = Field(default=None, max_length=500)


@router.post("/documents/{doc_id}/review")
async def review_document(
    doc_id: int, body: ReviewBody,
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
):
    """待审区审核（P38，maker-checker：创建人不可自审，KB §12）。"""
    try:
        result = await kb.review_document(session, principal.tenant_id, actor_of(principal),
                                          doc_id, body.decision, body.note)
    except (kb.KbError, kb.KbNotFound) as exc:
        raise _kb_err(exc) from exc
    return {"code": "OK", "data": result}


class DocUpdateBody(BaseModel):
    content: str = Field(min_length=30)
    title: str | None = Field(default=None, max_length=255)


@router.put("/documents/{doc_id}")
async def update_document(
    doc_id: int, body: DocUpdateBody,
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
):
    """版本化更新（批次 2）：doc_version+1，旧版可查不可检。创建人或管理员可操作。"""
    try:
        doc = await kb.get_document(session, principal.tenant_id, doc_id)
    except kb.KbNotFound as exc:
        raise _kb_err(exc) from exc
    if not _can_manage(principal, doc.creator_id):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "errors": ["仅创建人或管理员可更新该文档"]})
    try:
        result = await kb.update_document(session, principal.tenant_id, actor_of(principal),
                                          doc_id, body.content, body.title)
    except (kb.KbError, kb.KbNotFound) as exc:
        raise _kb_err(exc) from exc
    return {"code": "OK", "data": result}


@router.delete("/documents/{doc_id}")
async def invalidate_document(
    doc_id: int,
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
):
    """失效（软删，P39 出口）：不可见、不可检。创建人或管理员可操作。"""
    try:
        doc = await kb.get_document(session, principal.tenant_id, doc_id)
    except kb.KbNotFound as exc:
        raise _kb_err(exc) from exc
    if not _can_manage(principal, doc.creator_id):
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "errors": ["仅创建人或管理员可失效该文档"]})
    try:
        result = await kb.invalidate_document(session, principal.tenant_id, actor_of(principal), doc_id)
    except (kb.KbError, kb.KbNotFound) as exc:
        raise _kb_err(exc) from exc
    return {"code": "OK", "data": result}


@router.get("/documents/{doc_id}")
async def get_document_detail(
    doc_id: int,
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
):
    """文档详情（元数据 + 全文 chunk 序列）：P37 查看 / P38 审核前看内容共用。

    proposed/rejected 仅创建人与审核人（管理员）可见——maker-checker 的审核决策必须有内容依据。"""
    is_reviewer = principal.data_scope >= 2 or "tenant_admin" in principal.roles
    try:
        result = await kb.get_document_detail(session, principal.tenant_id, actor_of(principal), doc_id,
                                              is_reviewer=is_reviewer)
    except kb.KbNotFound as exc:
        raise _kb_err(exc) from exc
    return {"code": "OK", "data": result}


@router.get("/documents/{doc_id}/chunks/{seq}")
async def get_chunk(
    doc_id: int, seq: int, doc_version: int | None = Query(default=None),
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
):
    """引用回原文（打开时再鉴权，ITERATIONS I3 验收）；旧版本带 [已过期] 标注。"""
    await _rag_on(principal)
    is_reviewer = principal.data_scope >= 2 or "tenant_admin" in principal.roles
    try:
        result = await kb.get_chunk_text(session, principal.tenant_id, actor_of(principal),
                                         doc_id, seq, doc_version, is_reviewer=is_reviewer)
    except (kb.KbError, kb.KbNotFound) as exc:
        raise _kb_err(exc) from exc
    return {"code": "OK", "data": result}


class AskBody(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    space_key: str | None = None


@router.post("/search")
async def kb_search(body: AskBody, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """知识检索（P02 问一问后端）：三路召回 + 融合 + 拒答 + 引用。ff_rag 门控（附录 D：I3）。"""
    await _rag_on(principal)
    try:
        result = await kb.search(session, principal.tenant_id, principal.user_id,
                                 body.query, space_key=body.space_key,
                                 caller_tokens=kb_tokens(principal))  # 不展开 p:g（KB〔K22〕）
    except (kb.KbError, kb.KbNotFound, kb.KbRateLimit) as exc:
        raise _kb_err(exc) from exc
    return {"code": "OK", "data": result}


class AskAnswerBody(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    space_key: str | None = Field(default=None, max_length=64)


@router.post("/ask")
async def kb_ask(body: AskAnswerBody, session: AsyncSession = Depends(provide_session),
                 principal: PrincipalContext = Depends(require_principal)):
    """问一问带答案（B-R01 答案层，P02 升级）：检索 → 独立充分性判定 → 带引用答案。

    检索面（/search 语义不变）+ 答案面：引用逐字回指（〔AI4〕打回一次）、模型不可用降级
    返回检索列表（degraded 显式标记）；拒答走答案层独立判定（不复用检索 τ）。"""
    await _rag_on(principal)
    try:
        result = await kb.search(session, principal.tenant_id, principal.user_id,
                                 body.query, space_key=body.space_key,
                                 caller_tokens=kb_tokens(principal))
    except (kb.KbError, kb.KbNotFound, kb.KbRateLimit) as exc:
        raise _kb_err(exc) from exc
    from infra.config import get_settings

    require_serving = "local" if await _local_only(principal) else None
    answer_out = await kb_answer.answer(session, principal.tenant_id, principal.user_id,
                                        body.query, result.get("hits") or [],
                                        require_serving=require_serving)
    await session.commit()
    return {"code": "OK", "data": {**result, "answer": answer_out["answer"],
                                   "citations": answer_out["citations"],
                                   "answer_refused": answer_out["refused"],
                                   "answer_refuse_reason": answer_out.get("refuse_reason"),
                                   "answer_degraded": answer_out.get("degraded", False),
                                   "answer_degraded_reason": answer_out.get("degraded_reason"),
                                   "answer_model": answer_out.get("model")}}


async def _local_only(principal) -> bool:
    from .flags import is_flag_on

    try:
        return await is_flag_on(principal.tenant_id, "ff_local_only")
    except Exception:
        return False


class FeedbackBody(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    chunk_id: int
    doc_id: int
    doc_version: int = Field(default=1, ge=1)
    useful: bool  # True=采纳 / False=不准确
    comment: str | None = Field(default=None, max_length=500)


@router.post("/feedback", status_code=201)
async def add_feedback(body: FeedbackBody, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """问答反馈（P40）：被采纳率进融合权重（KB §6.1）。"""
    await _rag_on(principal)
    try:
        result = await kb.add_feedback(session, principal.tenant_id, principal.user_id,
                                       query=body.query, chunk_id=body.chunk_id,
                                       doc_id=body.doc_id, doc_version=body.doc_version,
                                       useful=body.useful, comment=body.comment)
    except (kb.KbError, kb.KbNotFound) as exc:
        raise _kb_err(exc) from exc
    return {"code": "OK", "data": result}


@router.get("/feedback/summary")
async def feedback_summary(session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """P40 统计面：采纳/不准确计数 + 最近驳回注记（反例回流）。"""
    await _rag_on(principal)
    return {"code": "OK", "data": await kb.feedback_summary(session, principal.tenant_id)}
