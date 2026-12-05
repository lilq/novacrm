"""KB 入库异步流水线（AI_KB_DESIGN §4.2 六段 / §4.5 Taskiq doc.parse·doc.embed 分队列）。

为什么异步：PDF/OCR 解析与 embedding 是秒级到分钟级的长任务，放在 API 请求内会占满
uvicorn 工作线程并在大文件上触发网关超时。流水线拆成两段、产物落 `kb_pipeline_run`：
- `parse`（file_broker，解析隔离队列）：原文 → 统一 Markdown（文本层 / VLM / OCR 兜底）；
- `embed`（standard_broker）：切分 → embedding → 文档/chunk 落库（ingest_document）。

断点/重跑：node+seq 唯一，失败节点留 error；同一 run_key 重入不会重跑已完成节点
（embed 段先查 parse 产物；文档入库按 content_sha 幂等）。
状态查询：GET /kb/ingest/{run_key}（节点列表 + 终态 + doc_id）；返回前剔除服务器路径。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path

from sqlalchemy import text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.config import get_settings
from infra.log import get_logger
from infra.snowflake import new_id

log = get_logger("kb.pipeline")

PIPELINE_KIND = "kb_ingest"
NODE_UPLOAD = "upload"
NODE_PARSE = "parse"
NODE_EMBED = "embed"


def run_key_for(file_id: int | str) -> str:
    return f"kb_ingest_{file_id}"


def parsed_path(tenant_id: int, run_key: str) -> Path:
    """解析产物临时文件（入库存活后删除；目录随 upload_dir，容器内共享同名卷）。"""
    d = Path(get_settings().upload_dir) / str(tenant_id) / "parsed"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{run_key}.md"


async def record_node(
    session: AsyncSession, tenant_id: int, run_key: str, node: str, *,
    status: str = "ok", output: dict | None = None, error: str | None = None,
    actor: tuple[int, str] = (0, "kb-pipeline"),
) -> None:
    """写节点产物（seq=同节点已有最大 seq+1，保留重试历史）。"""
    seq = (await session.execute(sql_text(
        "SELECT COALESCE(max(seq), 0) + 1 FROM kb_pipeline_run "
        "WHERE tenant_id = :t AND run_key = :rk AND node = :n"
    ), {"t": tenant_id, "rk": run_key, "n": node})).scalar_one()
    await session.execute(sql_text(
        "INSERT INTO kb_pipeline_run (id, tenant_id, pipeline_kind, run_key, node, seq, status, "
        "output, error, actor_type, creator_id, creator_name, gmt_create_time) "
        "VALUES (:id, :t, :kind, :rk, :node, :seq, :status, CAST(:out AS json), :err, "
        "2, :uid, :uname, now())"
    ), {"id": new_id(), "t": tenant_id, "kind": PIPELINE_KIND, "rk": run_key, "node": node,
        "seq": seq, "status": status,
        "out": None if output is None else json.dumps(output, ensure_ascii=False),
        "err": (error or "")[:2000] or None, "uid": actor[0], "uname": actor[1][:128]})


async def create_run(
    session: AsyncSession, tenant_id: int, *, file_id: int, space_key: str, title: str,
    doc_type: str, data_class: int, actor: tuple[int, str], scan_status: str,
) -> str:
    """上传段落库（调用方 commit 后再入队，避免 worker 读不到行）。"""
    run_key = run_key_for(file_id)
    await record_node(session, tenant_id, run_key, NODE_UPLOAD, output={
        "file_id": str(file_id), "space_key": space_key, "title": title,
        "doc_type": doc_type, "data_class": data_class, "scan_status": scan_status,
        "creator_id": str(actor[0]),
    }, actor=actor)
    return run_key


async def _load_file(session: AsyncSession, tenant_id: int, file_id: int):
    row = (await session.execute(sql_text(
        "SELECT id, file_name, storage_path, scan_status FROM sys_file "
        "WHERE tenant_id = :t AND id = :f AND deleted_at IS NULL"
    ), {"t": tenant_id, "f": file_id})).mappings().first()
    if row is None:
        raise ValueError(f"源文件不存在或已删除：{file_id}")
    if row["scan_status"] in ("quarantined", "infected"):
        raise ValueError(f"源文件未通过病毒扫描（{row['scan_status']}），拒绝入库")
    if not row["storage_path"] or not os.path.isfile(row["storage_path"]):
        raise ValueError("源文件不可读（存储路径缺失或文件已清理）")
    return row


async def parse_stage(
    session: AsyncSession, tenant_id: int, *, run_key: str, file_id: int,
    doc_type: str, actor: tuple[int, str] = (0, "kb-pipeline"),
) -> dict:
    """解析段：按类型走版面解析/文本解析，产物写临时 Markdown（不落全文进 JSONB）。"""
    from modules.docparse import parse_layout
    from modules.kb.parser import parse_content

    sf = await _load_file(session, tenant_id, file_id)
    raw = Path(sf["storage_path"]).read_bytes()
    engine, degraded, notes = "text", False, []
    if doc_type in ("pdf", "docx"):
        layout = await asyncio.to_thread(parse_layout, raw, doc_type, tenant_id=tenant_id)
        content = layout.to_markdown()
        engine, degraded, notes = layout.engine, layout.degraded, list(layout.notes[:5])
    else:
        content = parse_content(doc_type, raw, sf["file_name"] or "")
    content = (content or "").strip()
    if not content:
        raise ValueError("未能从文件中抽取到有效文本（扫描件 OCR 结果为空或文件内容为空）")
    path = parsed_path(tenant_id, run_key)
    path.write_text(content, encoding="utf-8")
    out = {
        "chars": len(content), "doc_type": doc_type, "engine": engine, "degraded": degraded,
        "notes": notes, "content_sha": hashlib.sha256(content.encode()).hexdigest(),
        "parsed_path": str(path),
    }
    await record_node(session, tenant_id, run_key, NODE_PARSE, output=out, actor=actor)
    return {"ok": True, **out}


async def embed_stage(
    session: AsyncSession, tenant_id: int, *, run_key: str, file_id: int | None,
    space_key: str, title: str, doc_type: str, data_class: int,
    actor: tuple[int, str] = (0, "kb-pipeline"),
) -> dict:
    """嵌入段：读 parse 产物 → 切分/embedding/入库；成功即删除临时全文。"""
    from modules.kb.service import ingest_document

    row = (await session.execute(sql_text(
        "SELECT output FROM kb_pipeline_run WHERE tenant_id = :t AND run_key = :rk "
        "AND node = :n AND status = 'ok' ORDER BY seq DESC LIMIT 1"
    ), {"t": tenant_id, "rk": run_key, "n": NODE_PARSE})).mappings().first()
    out = (row or {}).get("output") if row else None
    if isinstance(out, str):
        out = json.loads(out)
    if not out or not out.get("parsed_path"):
        raise ValueError("解析产物缺失（parse 段未成功），无法嵌入")
    path = Path(out["parsed_path"])
    if not path.is_file():
        raise ValueError("解析产物文件已丢失，请重跑解析段")
    content = path.read_text(encoding="utf-8")
    result = await ingest_document(
        session, tenant_id, actor, space_key=space_key, title=title, content=content,
        doc_type=doc_type, file_id=file_id, data_class=data_class,
    )
    await record_node(session, tenant_id, run_key, NODE_EMBED, output={
        "doc_id": result.get("doc_id"), "chunks": result.get("chunks"),
        "state": result.get("state"), "duplicate": result.get("duplicate", False),
        "data_class": result.get("data_class"),
    }, actor=actor)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
    return {"ok": True, **result}


async def mark_failed(
    session: AsyncSession, tenant_id: int, run_key: str, node: str, reason: str,
    actor: tuple[int, str] = (0, "kb-pipeline"),
) -> None:
    """终态失败留痕（worker 被取消/异常时由 on_fail 用新会话写）。"""
    await record_node(session, tenant_id, run_key, node, status="failed",
                      error=reason, actor=actor)


def _public_output(node: str, output: dict | None) -> dict | None:
    if not output:
        return None
    if node == NODE_PARSE:
        return {k: v for k, v in output.items() if k != "parsed_path"}
    if node == NODE_UPLOAD:
        return {k: v for k, v in output.items() if k != "storage_path"}
    return output


async def get_status(session: AsyncSession, tenant_id: int, run_key: str) -> dict:
    """流水线状态：queued / processing / done / failed（供上传后的前端轮询）。"""
    rows = (await session.execute(sql_text(
        "SELECT node, seq, status, output, error, gmt_create_time FROM kb_pipeline_run "
        "WHERE tenant_id = :t AND run_key = :rk AND deleted_at IS NULL ORDER BY id"
    ), {"t": tenant_id, "rk": run_key})).mappings().all()
    if not rows:
        return {"run_key": run_key, "status": "unknown", "nodes": []}
    nodes = []
    upload_meta: dict = {}
    doc_id = None
    failed = None
    for r in rows:
        out = r["output"]
        if isinstance(out, str):
            out = json.loads(out)
        if r["node"] == NODE_UPLOAD and out:
            upload_meta = _public_output(NODE_UPLOAD, out) or {}
        if r["node"] == NODE_EMBED and r["status"] == "ok" and out:
            doc_id = out.get("doc_id")
        if r["status"] == "failed":
            failed = {"node": r["node"], "error": r["error"]}
        nodes.append({"node": r["node"], "seq": r["seq"], "status": r["status"],
                      "output": _public_output(r["node"], out), "error": r["error"],
                      "time": r["gmt_create_time"]})
    if failed:
        status = "failed"
    elif doc_id:
        status = "done"
    elif any(n["node"] == NODE_PARSE and n["status"] == "ok" for n in nodes):
        status = "processing"
    else:
        status = "queued"
    return {"run_key": run_key, "status": status, "doc_id": doc_id,
            "upload": upload_meta, "failed": failed, "nodes": nodes}
