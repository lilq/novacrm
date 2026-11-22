"""知识文档解析（AI_KB_DESIGN §4.2/§4.3）。

v1 链路：md / txt 直读；pdf 取文本层（pypdf）。扫描版 PDF 的 OCR 链路属 I6
doc-parse（PaddleOCR）——本阶段遇到扫描件明确报错，不允许静默入库（KB §4.2）。
三重类型判定（扩展名+MIME+魔数）在路由层做，本模块只做内容抽取。
"""

from __future__ import annotations


class ParseError(Exception):
    """解析失败（明确拒绝，不静默入库）。"""


def parse_markdown(raw: str) -> str:
    """Markdown 直读（保留标题层级与表格标记，切分器依赖它们做结构感知）。"""
    return raw.strip()


def parse_pdf(raw: bytes, file_name: str) -> str:
    """PDF 文本层抽取（pypdf）。扫描件（无文本层）→ 明确报错走 I6 OCR 链路。"""
    try:
        from io import BytesIO

        from pypdf import PdfReader

        reader = PdfReader(BytesIO(raw))
        if len(reader.pages) > 500:
            raise ParseError("PDF 页数超限（≤500 页，完整版上传统一闸门 I6）")
        pages = []
        for i, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append(txt)
        total = "\n\n".join(pages).strip()
        # 全文几乎无文本层 → 扫描件（阈值：平均每页 < 20 字符）
        if not total or len(total) < len(reader.pages) * 20:
            raise ParseError(
                f"{file_name} 疑似扫描版 PDF（无文本层）——OCR 链路随投标中心（I6）上线，"
                "当前请上传文本版或 Markdown"
            )
        return total
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"PDF 解析失败：{exc}") from exc


def parse_content(doc_type: str, raw: bytes | str, file_name: str = "") -> str:
    """按类型分发解析，返回纯文本（结构标记保留给切分器）。"""
    if doc_type in ("md", "markdown"):
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
        return parse_markdown(text)
    if doc_type == "txt":
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
        return text.strip()
    if doc_type == "pdf":
        if isinstance(raw, str):
            raise ParseError("PDF 须以二进制上传")
        return parse_pdf(raw, file_name)
    raise ParseError(f"暂不支持的类型 {doc_type}（v1：md/txt/pdf 文本层；Word/扫描件随批次扩展）")
