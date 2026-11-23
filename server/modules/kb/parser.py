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
                f"{file_name} 疑似扫描版 PDF（无文本层）——请通过文件上传（purpose=ocr_card/tender）"
                "后调用 /ai/ocr 走 OCR 链路（I6），当前知识库入库只收文本版"
            )
        return total
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"PDF 解析失败：{exc}") from exc


def parse_docx(raw: bytes) -> str:
    """docx XML 文本抽取（w:t 节点；不引新依赖，与投标域解析同口径但独立实现——
    modules 内领域互不依赖，BUILD §4）。"""
    import io
    import zipfile
    import xml.etree.ElementTree as ET

    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    parts: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            if "word/document.xml" not in zf.namelist():
                raise ParseError("docx 缺少 word/document.xml 主部件")
            root = ET.fromstring(zf.read("word/document.xml"))
            for p in root.iter("{%s}p" % ns["w"]):
                runs = [t.text or "" for t in p.iter("{%s}t" % ns["w"])]
                if runs:
                    parts.append("".join(runs))
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"docx 解析失败：{exc}") from exc
    return "\n".join(parts)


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
    if doc_type == "docx":
        if isinstance(raw, str):
            raise ParseError("docx 须以二进制上传")
        return parse_docx(raw)
    raise ParseError(f"暂不支持的类型 {doc_type}（v1：md/txt/pdf/docx；扫描件走 /ai/ocr）")
