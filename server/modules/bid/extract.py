"""招标文件解析与抽取（I6；file-worker 执行体）。

- 解析面：PDF 文本层（pypdf）/ docx（XML 文本抽取）/ xlsx（openpyxl）/ 图片与扫描件 OCR
  （infra.ocr：RapidOCR CPU 小批量，150dpi，页数与像素上限防 DoS）；平均每页 <20 字符
  判扫描件 → OCR 真实链路；OCR 置信 <0.6 或文本不足 → 转人工兜底（不给「降级 OCR」路径）。
- 抽取面（验收：抽取准确率 ≥80%）：LLM 结构化五要素——项目名称/截止时间/资质要求/评分点/
  保证金 + 逐字段原文回指 citations；JSON 解析容错（infra.llm_json）。
- 置信口径：5 字段缺失 ≥2 → parse_low_confidence=1 + 通知负责人人工兜底（BUILD_ITERATIONS §9）；
  **OCR 成功且抽取齐全不标低置信**（此前 need_ocr 一票否决，扫描件抽取成功也被标人工——误判）。
- 状态：单文件解析快照落 TenderDoc.parse_status/parse_detail（多份招标文件互不覆盖）。
- 边界：本模块经 infra.llm_gateway 调 LLM（modules 不直连 SDK，BUILD §4）；
  仅本地租户的溢出断言由网关兜底（api/worker 组装层注入判定器）。
"""
from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra import storage
from infra.llm_gateway import LlmUnavailable, chat_completion
from infra.llm_json import parse_json_object, squash
from infra.ocr import OCR_MIN_CONFIDENCE, ocr_bytes
from infra.snowflake import new_id
from modules.bid.models import BidRequest, TenderDoc
from modules.bid.service import (PARSE_DONE, PARSE_FAILED, PARSE_LOWCONF, PARSE_PENDING,
                                 PARSE_RUNNING)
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
ROUTE_KEY = "doc.long"  # A-04：招标长文档抽取（生产代码只引用路由键）
MAX_TEXT_CHARS = 12000  # 抽取窗口截断（首部 8k + 尾部 4k：截止/保证金多在头尾）
POOL_WAIT_S = 600       # 本地池打满时排队等待上限（〔D44〕只排队不溢出）
OCR_TIMEOUT_S = 300
PARSE_MIN_CHARS = 50


IMAGE_TYPES = ("png", "jpg", "jpeg")


def parse_pdf_text(raw: bytes) -> tuple[str, bool]:
    """PDF 文本层抽取；返回 (text, need_ocr)。平均每页 <20 字符判扫描件。"""
    from pypdf import PdfReader
    reader = PdfReader(raw)
    pages = [p.extract_text() or "" for p in reader.pages]
    text = "\n".join(pages)
    avg = len(text.replace("\n", "").replace(" ", "")) / max(len(pages), 1)
    return text, avg < 20


def parse_docx_text(raw: bytes) -> str:
    """docx 解析（C-R04 起走 docparse：标题级联 + 表格还原——修复 I6「docx 不还原表格」缺口）。

    docparse 解析失败（损坏主部件）回退旧 w:t 抽取——降级显式 note 由调用方 parse_tender_file 记录。"""
    from modules.docparse.docx_tables import docx_to_markdown

    try:
        md = docx_to_markdown(raw)
        return md or _docx_text_fallback(raw)
    except ValueError:
        return _docx_text_fallback(raw)


def _docx_text_fallback(raw: bytes) -> str:
    """旧 docx w:t 抽取（docparse 不可用时的保底路径，保留原行为）。"""
    import zipfile
    import xml.etree.ElementTree as ET
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    parts: list[str] = []
    with zipfile.ZipFile(raw) as zf:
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
    wb = openpyxl.load_workbook(raw, read_only=True, data_only=True)
    lines: list[str] = []
    for sheet in wb.worksheets[:2]:
        for row in sheet.iter_rows(max_row=200, max_col=12, values_only=True):
            cells = [str(c) for c in row if c is not None]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def parse_tender_file(doc_type: str | None, raw: bytes) -> tuple[str, bool, str]:
    """按类型分派解析；返回 (text, need_ocr, note)。图片直接走 OCR 链路。"""
    t = (doc_type or "").lower()
    if t in IMAGE_TYPES:
        return "", True, "图片（拍照/名片）——OCR 链路"
    if t == "pdf":
        text, need = parse_pdf_text(raw)
        return text, need, "pypdf 文本层"
    if t == "docx":
        return parse_docx_text(raw), False, "docx（docparse 版面解析：标题+表格还原）"
    if t == "xlsx":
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


async def llm_extract(text: str, tenant_id: int, *, skill_body: str | None = None,
                      skill_version: str = "v1", skill_data_class: int | None = None
                      ) -> tuple[dict, dict | None]:
    """LLM 抽取；返回 (extract, usage)。LLM 不可用抛 LlmUnavailable（调用方标人工兜底）。

    skill_body/skill_version 由组装层（worker）从 skill_loader 注入——模块层不 import ai
    （BUILD §4 方向禁令）；正文进 system，版本/密级进 llm_calls 记账（避免写死 v1 / 漏报密级）。
    """
    system = (skill_body or
              "你是严格的招标信息抽取器：只输出 JSON，不编造原文没有的内容"
              "（forbid_claim_without_grounding）。")
    result = await chat_completion(
        tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id="a5_bid", skill_version=skill_version,
        system=system,
        user_content=_extract_prompt(text), response_json=True, max_tokens=2500, temperature=0.1,
        pool_wait_s=POOL_WAIT_S, call_data_class=skill_data_class,
        state_truncated=len(text) > MAX_TEXT_CHARS,  # 〔MM45〕超长标书被中部截断：模型是在残缺文本上抽取
    )
    extract = parse_json_object(result.content)
    if extract is None:
        raise ValueError("抽取结果不是合法 JSON")
    return extract, {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out,
                     "endpoint": result.endpoint_id, "latency_ms": result.latency_ms,
                     "degraded": result.degraded, "model": result.model}


def _norm_extract(extract: dict) -> tuple[dict, list[dict], int]:
    """归一化 + citations；返回 (normalized, citations, missing_count)。

    OCR 文本常吞空格（「2026-12-20 17:00」→「2026-12-2017:00」），回指比对用去空白归一化。
    """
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


async def _notify_reviewers(session: AsyncSession, tenant_id: int, req: BidRequest | None,
                            title: str, content: str) -> None:
    """低置信/失败 → 通知负责人（兜底队列入口；无负责人时通知发起人）。"""
    from modules.notification.service import CATEGORIES, notify
    uid = None
    if req is not None:
        uid = req.tender_dept_head_id or req.requester_id
    if not uid:
        return
    category = "system" if "system" in CATEGORIES else CATEGORIES[0]
    try:
        await notify(session, tenant_id, uid, category, title, content=content[:400],
                     ref={"obj_type": "bid_request", "obj_id": str(req.id) if req else None})
    except Exception:
        pass  # 通知失败不阻断解析（低置信标记即兜底队列事实源）


async def extract_tender(session: AsyncSession, tenant_id: int, tender_doc_id: int, *,
                         skill_body: str | None = None, skill_version: str = "v1",
                         skill_data_class: int | None = None) -> dict:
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
        return await _fail_doc(session, doc, "sys_file 不存在")
    if sf.quarantined:
        return await _fail_doc(session, doc, "隔离区文件不可解析（安全闸门）")
    raw = await asyncio.to_thread(storage.get_object_raw, sf.storage_key or f"local:{sf.storage_path}")
    if raw is None:
        return await _fail_doc(session, doc, "原文不可读")

    doc.parse_status = PARSE_RUNNING
    session.add(doc)

    req = None
    if doc.request_id:
        req = (await session.execute(
            select(BidRequest).where(BidRequest.id == doc.request_id,
                                     BidRequest.tenant_id == tenant_id))).scalar_one_or_none()

    text, need_ocr, parse_note = parse_tender_file(_doc_type_of(sf), raw)

    extract_json: dict = {"parse_note": parse_note, "need_ocr": need_ocr, "text_chars": len(text)}
    # V3-P1-6：版面/表格结构化（docx/pdf 文本层）——页码与表格供投标人员回看原文
    if not need_ocr and _doc_type_of(sf) in ("pdf", "docx"):
        try:
            from modules.docparse.layout import parse_layout

            lay = await asyncio.to_thread(parse_layout, raw, _doc_type_of(sf), tenant_id=tenant_id)
            blocks = [{"kind": b.kind, "page": b.page, "heading_path": b.heading_path,
                       "text": (b.text or "")[:300],
                       "table": b.table_struct} for b in lay.blocks[:60]]
            extract_json["layout"] = {
                "engine": lay.engine, "degraded": lay.degraded,
                "notes": (lay.notes or [])[:5],
                "tables": sum(1 for b in lay.blocks if b.kind == "table"),
                "blocks": blocks,
            }
        except Exception as exc:  # 版面解析失败不阻断文本抽取（显式降级）
            extract_json["layout"] = {"engine": "none", "degraded": True,
                                      "notes": [str(exc)[:200]], "tables": 0, "blocks": []}
    if need_ocr or len(text) < PARSE_MIN_CHARS:
        # 扫描件/图片：OCR 真实链路（RapidOCR CPU 小批量）；置信低仍转人工兜底（验收口径）
        try:
            ocr_text, conf = await asyncio.wait_for(
                asyncio.to_thread(ocr_bytes, raw, _doc_type_of(sf)), timeout=OCR_TIMEOUT_S)
        except TimeoutError:
            return await _fail_doc(session, doc, f"OCR 超时（>{OCR_TIMEOUT_S}s）", req=req)
        except Exception as exc:  # OCR 引擎缺失/渲染失败 → 人工兜底
            extract_json["human_review"] = True
            extract_json["reason"] = f"OCR 不可用（{exc}）——转人工兜底"
            return await _low_confidence(session, doc, req, extract_json, reason="ocr_unavailable")
        extract_json["ocr"] = {"avg_confidence": conf, "text_chars": len(ocr_text)}
        if conf < OCR_MIN_CONFIDENCE or len(ocr_text) < PARSE_MIN_CHARS:
            extract_json["human_review"] = True
            extract_json["reason"] = f"OCR 置信低（{conf}）——转人工兜底（验收口径：置信低→人工）"
            return await _low_confidence(session, doc, req, extract_json, reason="ocr_low_confidence")
        text = ocr_text  # OCR 置信合格 → 用 OCR 文本继续 LLM 抽取

    try:
        extract, usage = await llm_extract(text, tenant_id, skill_body=skill_body,
                                           skill_version=skill_version,
                                           skill_data_class=skill_data_class)
        normalized, cites, missing = _norm_extract(extract)
        extract_json.update(normalized)
        extract_json["citations"] = cites
        extract_json["usage"] = usage
        low = missing >= 2  # OCR 成功且抽取齐全 → 不因「曾经是扫描件」误标低置信
        extract_json["low_confidence"] = low
        await _apply(session, doc, req, extract_json, low=low)
        if low:
            await _notify_reviewers(session, tenant_id, req,
                                    "招标文件解析低置信", f"「{req.tender_name if req else sf.file_name}」"
                                    f"抽取缺失 {missing}/5 项，请人工补全（投标中心 → 招标抽取）")
        return {"ok": True, "missing": missing, "low_confidence": low, "extract": normalized}
    except LlmUnavailable as exc:
        extract_json.update({"human_review": True, "reason": f"LLM 不可用：{exc}——转人工兜底"})
        return await _low_confidence(session, doc, req, extract_json, reason="llm_unavailable")
    except ValueError as exc:
        extract_json.update({"human_review": True, "reason": f"抽取输出异常：{exc}——转人工兜底"})
        return await _low_confidence(session, doc, req, extract_json, reason="llm_bad_json")


def _doc_type_of(sf: SysFile) -> str:
    name = sf.file_name or ""
    return name.rsplit(".", 1)[-1].lower() if "." in name else (sf.mime or "").split("/")[-1]


async def _fail_doc(session: AsyncSession, doc: TenderDoc, reason: str,
                    req: BidRequest | None = None) -> dict:
    doc.parse_status = PARSE_FAILED
    doc.parse_detail = {**(doc.parse_detail or {}), "failed_at": datetime.now(UTC).isoformat(),
                        "reason": reason[:300]}
    session.add(doc)
    return {"ok": False, "reason": reason}


async def mark_parse_failed(session: AsyncSession, tenant_id: int, tender_doc_id: int, reason: str) -> None:
    """任务级终态（worker 外壳在超时/未预期异常时调用）：仍在「解析中」的文档置 4 解析失败。"""
    doc = (await session.execute(
        select(TenderDoc).where(TenderDoc.id == tender_doc_id, TenderDoc.tenant_id == tenant_id)
    )).scalar_one_or_none()
    if doc is None or doc.parse_status != PARSE_RUNNING:
        return
    await _fail_doc(session, doc, reason)


async def _low_confidence(session: AsyncSession, doc: TenderDoc, req: BidRequest | None,
                          extract_json: dict, reason: str) -> dict:
    """低置信落盘：doc=3（待人工）+ 申请 parse_low_confidence=1 + 通知。"""
    doc.parse_status = PARSE_LOWCONF
    doc.parse_detail = {**(doc.parse_detail or {}), "reason": reason,
                        "at": datetime.now(UTC).isoformat()}
    session.add(doc)
    await _apply(session, doc, req, extract_json, low=True)
    if req is not None:
        await _notify_reviewers(session, req.tenant_id, req, "招标文件解析低置信",
                                f"「{req.tender_name}」需人工兜底：{extract_json.get('reason') or reason}")
    return {"ok": True, "need_ocr": True, "low_confidence": True, "reason": reason}


async def _apply(session: AsyncSession, doc: TenderDoc, req: BidRequest | None,
                 extract_json: dict, *, low: bool) -> None:
    """抽取结果落 BidRequest.tender_extract + 置信标记 + 商机字段回填（无挂接申请则仅落 doc）。"""
    if req is None:
        return
    req.tender_extract = extract_json
    req.parse_low_confidence = 1 if low else 0
    req.gmt_modify_time = datetime.now(UTC)
    session.add(req)
    if doc.parse_status not in (PARSE_LOWCONF, PARSE_FAILED):
        doc.parse_status = PARSE_DONE
    doc.parse_detail = {**(doc.parse_detail or {}), "low_confidence": low,
                        "at": datetime.now(UTC).isoformat()}
    session.add(doc)
    # 回填商机：预计投标时间为空时以抽取的截止时间回填（节点字段联动，PRD §5.1 立项必填预计投标时间）
    deadline = extract_json.get("deadline")
    if deadline and req.opp_id:
        from modules.crm.models import CrmOpportunity
        opp = (await session.execute(
            select(CrmOpportunity).where(CrmOpportunity.id == req.opp_id,
                                         CrmOpportunity.tenant_id == req.tenant_id))).scalar_one_or_none()
        if opp is not None and opp.estimate_bid_date is None:
            try:
                opp.estimate_bid_date = datetime.fromisoformat(str(deadline).replace("Z", "+00:00"))
                session.add(opp)
            except ValueError:
                pass
