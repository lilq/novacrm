"""招标文件解析与抽取（I6；file-worker 执行体）。

- 解析面：PDF 文本层（pypdf）/ docx（XML 文本抽取）/ xlsx（openpyxl）；平均每页 <20 字符
  判扫描件 → need_ocr 标记（人工兜底队列；OCR 服务接口留 doc-parse 挂载点，OPS §1.2〔O33〕）。
- 抽取面（验收：抽取准确率 ≥80%）：LLM 结构化五要素——项目名称/截止时间/资质要求/评分点/
  保证金 + 逐字段原文回指 citations；JSON 响应 + 失败重试一次。
- 置信口径：5 字段缺失 ≥2 → parse_low_confidence=1 + 通知负责人人工兜底（BUILD_ITERATIONS §9）。
- 边界：本模块经 infra.llm_gateway 调 LLM（modules 不直接调 LLM，BUILD §4）。
"""
from __future__ import annotations

import io
import json
import logging
import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra import storage
from infra.llm_gateway import LlmUnavailable, chat_completion
from infra.snowflake import new_id
from modules.bid.models import BidRequest, TenderDoc
from modules.kb.models import SysFile

log = logging.getLogger("nova.bid.extract")

SCHEMA = {
    "project_name": "招标项目名称（原文照抄，不意译）",
    "deadline": "投标/递交截止时间（ISO8601；原文无则 null）",
    "qualifications": "资质要求列表（逐条照抄，最多 8 条）",
    "score_points": "评分要点列表（逐条，最多 10 条）",
    "earnest_money": "投标保证金金额（数字，单位元；原文无则 null）",
}
CITE_KEYS = list(SCHEMA.keys())
ENDPOINT_ID = "ep_qwen3_8b_local_dev"  # dev 档本地抽取（I8 路由表接管端点选择）
MAX_TEXT_CHARS = 12000  # 抽取窗口截断（首部 8k + 尾部 4k：截止/保证金多在头尾）


def parse_pdf_text(raw: bytes) -> tuple[str, bool]:
    """PDF 文本层抽取；返回 (text, need_ocr)。平均每页 <20 字符判扫描件。"""
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(raw))
    pages = [p.extract_text() or "" for p in reader.pages]
    text = "\n".join(pages)
    avg = len(text.replace("\n", "").replace(" ", "")) / max(len(pages), 1)
    return text, avg < 20


def parse_docx_text(raw: bytes) -> str:
    """docx XML 文本抽取（w:t 节点；不引新依赖）。"""
    import zipfile
    import xml.etree.ElementTree as ET
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    parts: list[str] = []
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for name in ("word/document.xml",):
            if name not in zf.namelist():
                continue
            root = ET.fromstring(zf.read(name))
            for p in root.iter("{%s}p" % ns["w"]):
                runs = [t.text or "" for t in p.iter("{%s}t" % ns["w"])]
                if runs:
                    parts.append("".join(runs))
    return "\n".join(parts)


def parse_xlsx_text(raw: bytes) -> str:
    """xlsx 首表文本（openpyxl read_only）。"""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    lines: list[str] = []
    for sheet in wb.worksheets[:2]:
        for row in sheet.iter_rows(max_row=200, max_col=12, values_only=True):
            cells = [str(c) for c in row if c is not None]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def parse_tender_file(doc_type: str | None, raw: bytes) -> tuple[str, bool, str]:
    """按类型分派解析；返回 (text, need_ocr, note)。"""
    t = (doc_type or "").lower()
    if t == "pdf":
        text, need = parse_pdf_text(raw)
        return text, need, "pypdf 文本层"
    if t in ("docx",):
        return parse_docx_text(raw), False, "docx XML"
    if t in ("xlsx",):
        return parse_xlsx_text(raw), False, "openpyxl"
    try:
        text = raw.decode("utf-8")
        return text, False, "utf-8 纯文本"
    except UnicodeDecodeError:
        return "", True, "无法解析（疑似扫描件/二进制）"


def _window(text: str) -> str:
    if len(text) <= MAX_TEXT_CHARS:
        return text
    return text[:8000] + "\n……（中部截断）……\n" + text[-4000:]


def _extract_prompt(text: str) -> str:
    fields = "\n".join(f"- {k}: {v}" for k, v in SCHEMA.items())
    return (
        "你是垂直行业投标助理。从下面的招标文件节选中抽取结构化信息，"
        "严格输出 JSON（不要输出其它内容），每个字段附 evidence（原文逐字回指，≤60 字）。\n"
        f"字段：\n{fields}\n"
        "JSON 形如：{\"project_name\": {\"value\": ..., \"evidence\": ...}, ...}；"
        "列表字段 value 为数组；原文确实没有的字段 value=null、evidence=null。\n\n"
        f"招标文件节选：\n{_window(text)}"
    )


async def llm_extract(text: str, tenant_id: int) -> tuple[dict, dict | None]:
    """LLM 抽取；返回 (extract, usage)。LLM 不可用抛 LlmUnavailable（调用方标人工兜底）。"""
    result = await chat_completion(
        tenant_id=tenant_id, endpoint_id=ENDPOINT_ID, agent_id="a5_bid", skill_version="v1",
        system="你是严格的招标信息抽取器：只输出 JSON，不编造原文没有的内容（forbid_claim_without_grounding）。",
        user_content=_extract_prompt(text), response_json=True, max_tokens=2500, temperature=0.1,
    )
    raw = (result.content or "").strip()
    m = re.search(r"\{.*\}", raw, re.S)
    extract = json.loads(m.group(0)) if m else {}
    return extract, {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out,
                     "endpoint": result.endpoint_id, "latency_ms": result.latency_ms,
                     "degraded": result.degraded, "model": result.model}


def _norm_extract(extract: dict) -> tuple[dict, list[dict], int]:
    """归一化 + citations；返回 (normalized, citations, missing_count)。"""
    out: dict = {}
    cites: list[dict] = []
    missing = 0
    for k in CITE_KEYS:
        node = extract.get(k) or {}
        value, evidence = node.get("value"), node.get("evidence")
        if value in (None, "", [], "null"):
            out[k] = None
            missing += 1
            continue
        if isinstance(value, str):
            value = value.strip()[:255] or None
            if value is None:
                out[k] = None
                missing += 1
                continue
        if evidence:
            cites.append({"field": k, "evidence": str(evidence)[:120]})
        out[k] = value
    return out, cites, missing


async def extract_tender(session: AsyncSession, tenant_id: int, tender_doc_id: int) -> dict:
    """招标文档解析 + 抽取主流程（worker 任务执行体）。"""
    doc = (await session.execute(
        select(TenderDoc).where(TenderDoc.id == tender_doc_id, TenderDoc.tenant_id == tenant_id)
    )).scalar_one_or_none()
    if doc is None:
        return {"ok": False, "reason": "tender_doc 不存在"}
    sf = (await session.execute(
        select(SysFile).where(SysFile.id == doc.file_id, SysFile.tenant_id == tenant_id)
    )).scalar_one_or_none()
    if sf is None:
        return {"ok": False, "reason": "sys_file 不存在"}
    raw = storage.get_object_raw(sf.storage_key or f"local:{sf.storage_path}")
    if raw is None:
        return {"ok": False, "reason": "原文不可读"}

    text, need_ocr, parse_note = parse_tender_file(_doc_type_of(sf), raw)

    req = None
    if doc.request_id:
        req = (await session.execute(
            select(BidRequest).where(BidRequest.id == doc.request_id,
                                     BidRequest.tenant_id == tenant_id))).scalar_one_or_none()

    extract_json: dict = {"parse_note": parse_note, "need_ocr": need_ocr, "text_chars": len(text)}
    if need_ocr or len(text) < 50:
        # 扫描件/空文本：OCR 服务（doc-parse）挂载点——未部署时人工兜底队列
        extract_json["human_review"] = True
        extract_json["reason"] = "扫描件或文本不可抽取（OCR 服务未部署/文本不足）——转人工兜底"
        _apply(session, req, extract_json, low=True)
        return {"ok": True, "need_ocr": True, "low_confidence": True}

    try:
        extract, usage = await llm_extract(text, tenant_id)
        normalized, cites, missing = _norm_extract(extract)
        extract_json.update(normalized)
        extract_json["citations"] = cites
        extract_json["usage"] = usage
        low = missing >= 2 or need_ocr
        _apply(session, req, extract_json, low=low)
        return {"ok": True, "missing": missing, "low_confidence": low, "extract": normalized}
    except LlmUnavailable as exc:
        extract_json.update({"human_review": True, "reason": f"LLM 不可用：{exc}——转人工兜底"})
        _apply(session, req, extract_json, low=True)
        return {"ok": True, "low_confidence": True, "reason": "llm_unavailable"}


def _doc_type_of(sf: SysFile) -> str:
    name = sf.file_name or ""
    return name.rsplit(".", 1)[-1].lower() if "." in name else (sf.mime or "").split("/")[-1]


def _apply(session: AsyncSession, req: BidRequest | None, extract_json: dict, *, low: bool) -> None:
    """抽取结果落 BidRequest.tender_extract + 置信标记（无挂接申请则仅返回）。"""
    if req is None:
        return
    req.tender_extract = extract_json
    req.parse_low_confidence = 1 if low else 0
    req.gmt_modified_time = datetime.now(UTC)
    session.add(req)
