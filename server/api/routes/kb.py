"""知识库路由（I3：P37 知识库管理 + P02 问一问后端）。

上传入库：md/txt 文本 + PDF 文本层（扫描件 → 明确报错走 I6 OCR 链路）；
类型判定：扩展名 + MIME + 魔数三重一致（KB §4.2）。
"""

from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.kb import service as kb
from ..deps import actor_of, require_principal
from modules.identity.service import PrincipalContext

router = APIRouter(prefix="/kb", tags=["kb"])

# 三重类型判定（KB §4.2）：扩展名 + MIME + 麻雀虽小的魔数集
ALLOWED = {
    "md": {"ext": {".md", ".markdown"}, "mime": {"text/markdown", "text/plain", "application/octet-stream"}},
    "txt": {"ext": {".txt"}, "mime": {"text/plain", "application/octet-stream"}},
    "pdf": {"ext": {".pdf"}, "mime": {"application/pdf", "application/octet-stream"}},
}
MAGIC = {b"%PDF": "pdf"}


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


@router.post("/documents", status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    space_key: str = Form(...),
    title: str | None = Form(None),
    session: AsyncSession = Depends(provide_session),
    principal: PrincipalContext = Depends(require_principal),
):
    """上传知识文档：解析 → 切分 → 嵌入 → 入库（sha 幂等；同内容不重建）。"""
    raw = await file.read()
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["文件过大（≤20MB，完整闸门 I6）"]})
    doc_type = _detect_type(file.filename or "unknown", file.content_type, raw[:16])
    from modules.kb.parser import ParseError, parse_content

    try:
        content = parse_content(doc_type, raw, file.filename or "")
    except ParseError as exc:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": [str(exc)]}) from exc
    title = (title or file.filename.rsplit(".", 1)[0] or "未命名文档")[:255]
    try:
        result = await kb.ingest_document(
            session, principal.tenant_id, actor_of(principal),
            space_key=space_key, title=title, content=content, doc_type=doc_type,
        )
    except kb.KbError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    return {"code": "OK", "data": {**result, "title": title, "doc_type": doc_type}}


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
        raise HTTPException(status_code=422, detail={"code": exc.code, "errors": exc.errors}) from exc
    return {"code": "OK", "data": {**result, "title": title}}


@router.get("/documents")
async def list_documents(space_key: str | None = None, page: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=200),
                         session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """知识文档列表（P37）。"""
    from sqlalchemy import func

    conds = ["d.tenant_id = :t", "d.deleted_at IS NULL"]
    params: dict = {"t": principal.tenant_id}
    if space_key:
        conds.append("d.space_key = :space")
        params["space"] = space_key
    where = " AND ".join(conds)
    total = (await session.execute(sql_text := __import__("sqlalchemy").text(
        f"SELECT count(*) FROM kb_document d WHERE {where}"), params)).scalar_one()
    params["off"] = (page - 1) * page_size
    params["lim"] = page_size
    rows = (await session.execute(sql_text(
        f"SELECT d.id, d.space_key, d.title, d.doc_type, d.doc_version, d.state, d.chunk_count, "
        f"d.gmt_create_time FROM kb_document d WHERE {where} ORDER BY d.id DESC LIMIT :lim OFFSET :off"
    ), params)).mappings().all()
    return {"code": "OK", "total": total,
            "data": [{"id": str(r["id"]), "space_key": r["space_key"], "title": r["title"],
                      "doc_type": r["doc_type"], "doc_version": r["doc_version"], "state": r["state"],
                      "chunk_count": r["chunk_count"], "time": r["gmt_create_time"]} for r in rows]}


class AskBody(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    space_key: str | None = None


@router.post("/search")
async def kb_search(body: AskBody, session: AsyncSession = Depends(provide_session), principal: PrincipalContext = Depends(require_principal)):
    """知识检索（P02 问一问后端）：混合检索 + 拒答 + 引用。ff_rag 门控（附录 D：I3）。"""
    from .flags import is_flag_on

    if not await is_flag_on(principal.tenant_id, "ff_rag"):
        raise HTTPException(status_code=403, detail={"code": "KB.DISABLED",
                                                     "message": "知识问答未开启（ff_rag），请管理员在设置页开启"})
    result = await kb.search(session, principal.tenant_id, principal.user_id,
                             body.query, space_key=body.space_key)
    return {"code": "OK", "data": result}
