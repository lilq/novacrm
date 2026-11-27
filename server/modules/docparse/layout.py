"""版面解析引擎链（C-R04）：paddle → vlm → rapid/text，降级显式（engine/degraded/notes）。

各引擎只负责「把字节流变成带结构的 blocks」；表格结构化（table_struct）与切分语义
（heading_path/表格原子化）在本层统一完成，与 KB chunker 语义对齐（block_kind=2）。

- paddle：PaddleOCR 3.x PP-StructureV3 版面流水线（TECH §1.2 登记）。NOVA_DOCPARSE_PADDLE=1
  且 `paddleocr` 包可导入才启用；权重缺失/推理异常 → 降级下一引擎并 note 留痕。
- vlm：扫描件/图片 → 路由表 `vision` 键（Qwen3-VL-8B-Instruct 定案）——经 infra 网关
  image 输入；端点不可用（当前 candidates 为空）→ 降级 rapid，note 显式标记。
- rapid：pypdf 文本层（平均每页 ≥20 字）或 infra.ocr RapidOCR（扫描件保底）。
- text：纯文本/markdown 输入直通（无 OCR）。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

IMAGE_EXTS = {"png", "jpg", "jpeg"}
TEXT_EXTS = {"md", "txt", "markdown", ""}


@dataclass
class LayoutBlock:
    kind: str                                  # "heading" | "para" | "table"
    text: str
    heading_path: list[str] = field(default_factory=list)
    table_struct: dict | None = None           # kind=table：{headers, rows, n_rows, n_cols}
    page: int | None = None


@dataclass
class LayoutDoc:
    engine: str                                # paddle | vlm | rapid | text
    blocks: list[LayoutBlock] = field(default_factory=list)
    degraded: bool = False                     # True = 未走首选引擎（paddle/vlm）
    notes: list[str] = field(default_factory=list)

    def to_markdown(self) -> str:
        """blocks → markdown 文本（表格行以 | 承载——下游 chunker 识别为原子表格块）。"""
        lines: list[str] = []
        for b in self.blocks:
            if b.kind == "heading":
                lines.append(b.text)
            elif b.kind == "table" and b.table_struct:
                t = b.table_struct
                lines.append("| " + " | ".join(t["headers"]) + " |")
                lines.append("|" + "|".join([" --- "] * t["n_cols"]) + "|")
                lines.extend("| " + " | ".join(r) + " |" for r in t["rows"])
            else:
                lines.append(b.text)
            lines.append("")
        return "\n".join(lines).strip()


def _paddle_enabled() -> bool:
    """paddle 完整版双条件：env 显式启用 + 包可导入（权重缺失在调用时再降级）。"""
    if os.getenv("NOVA_DOCPARSE_PADDLE", "") != "1":
        return False
    try:
        import paddleocr  # noqa: F401  接口探针（P1-03：探针与推理同路径——启用即可用，不再「启用即失败」）

        return True
    except Exception:
        return False


def paddle_capability() -> dict:
    """能力探针（§7.5 /health/ready）：paddle 分支的真实可用态（如实上报，不谎报装配位）。"""
    return {
        "enabled": os.getenv("NOVA_DOCPARSE_PADDLE", "") == "1",
        "package": _package_importable(),
        "available": _paddle_enabled(),
    }


def _package_importable() -> bool:
    try:
        import paddleocr  # noqa: F401

        return True
    except Exception:
        return False


_pp_pipeline = None  # PP-StructureV3 实例（进程内复用；首次调用懒初始化）


def _get_pp_pipeline():
    """PP-StructureV3 懒单例（权重自动下载/加载较重——只初始化一次）。"""
    global _pp_pipeline
    if _pp_pipeline is not None:
        return _pp_pipeline
    from paddleocr import PPStructureV3

    _pp_pipeline = PPStructureV3()
    return _pp_pipeline


def _paddle_parse(raw: bytes, ext: str) -> list[LayoutBlock]:
    """PP-StructureV3 版面流水线（P1-03 真实接入：环境装好 paddleocr 后即为可用引擎）。

    输出映射：parsing_res_list 的 block_label ∈ title/figure_title/table_title → heading（含
    heading_path）；text → para；table_res_list 的 html 还原为表格原子块（quote 转换与
    .tables/markdown_table_to_struct 同语义）。包/权重/推理失败抛异常 → 调用方降级并 note 留痕。
    """
    import tempfile
    from pathlib import Path

    pipeline = _get_pp_pipeline()
    # PPStructureV3.predict 输入为文件路径/ndarray；字节流落临时文件（后缀参与类型识别）
    suffix = f".{ext}" if ext else ".bin"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as fh:
        fh.write(raw)
        tmp = Path(fh.name)
    try:
        outputs = pipeline.predict(str(tmp))
    finally:
        tmp.unlink(missing_ok=True)

    from .tables import markdown_table_to_struct

    blocks: list[LayoutBlock] = []
    path_now: list[str] = []
    for res in outputs:
        data = res.json if hasattr(res, "json") else getattr(res, "res", {}) or {}
        # paddleocr 3.2 的 LayoutParsingResultV2.json = {'res': {...}}——内层才是字段面（3.1 为平铺，双形兼容）
        inner = data.get("res") if isinstance(data, dict) and isinstance(data.get("res"), dict) else data
        if not isinstance(inner, dict):
            continue
        page = inner.get("page_index")
        # 1) 版面块（paddleocr 3.2 标签：paragraph_title/doc_title=标题、text=正文、table=表格占位、
        #    figure/figure_title=图与图题、abstract=摘要——未知标签一律按正文块兜底）
        heading_labels = {"paragraph_title", "doc_title", "title", "figure_title", "table_title",
                          "header", "footer_title", "seal", "number"}
        for item in inner.get("parsing_res_list") or []:
            label = str(item.get("block_label") or "").lower()
            content = (item.get("block_content") or "").strip()
            if not content or label == "table":  # 表格占位块的内容由 table_res_list 还原（更准）
                continue
            if label in heading_labels:
                path_now = path_now[-2:] + [content[:64]]  # 深层栈截断（与 markdown 链 heading_path 语义对齐）
                blocks.append(LayoutBlock(kind="heading", text=content, heading_path=list(path_now), page=page))
            else:
                blocks.append(LayoutBlock(kind="para", text=content, heading_path=list(path_now), page=page))
        # 2) 表格独立结果（table_res_list：pred_html → markdown 行再结构化——与解析链表格语义对齐）
        for t in inner.get("table_res_list") or []:
            html = (t.get("pred_html") or t.get("html") or "").strip()
            if not html:
                continue
            md = _html_table_to_markdown(html)
            tbl = markdown_table_to_struct(md.splitlines())
            blocks.append(LayoutBlock(kind="table", text=md, heading_path=list(path_now), table_struct=tbl, page=page))
    if not blocks:
        raise RuntimeError("paddle 推理返回空结果（页数 0 或全空白页）")
    return blocks


def _html_table_to_markdown(html: str) -> str:
    """PP-StructureV3 表格 html → markdown 行（markdown_table_to_struct 的输入形态）。"""
    import re

    rows: list[list[str]] = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S | re.I):
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)]
        if cells:
            rows.append(cells)
    if not rows:
        return ""
    n = max(len(r) for r in rows)
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + "|".join([" --- "] * n) + "|"]
    lines.extend("| " + " | ".join((r + [""] * (n - len(r)))[:n]) + " |" for r in rows[1:])
    return "\n".join(lines)


def _markdown_blocks_to_layout(text: str, engine: str, page: int | None = None) -> LayoutDoc:
    """markdown 文本 → LayoutDoc（版面还原语义：标题独立成块 + heading_path 栈 + 表格原子块）。

    与 KB chunker（入库切分器，带 300–800 字与重叠逻辑）关注点分离：本函数只做逐块映射，
    不做长度切分——下游按需再切。"""
    import re

    from .tables import markdown_table_to_struct

    heading_re = re.compile(r"^(#{1,6})\s+(.+)$")
    blocks: list[LayoutBlock] = []
    headings: dict[int, str] = {}
    buf: list[str] = []
    path_now: list[str] = []

    def flush() -> None:
        t = "\n".join(buf).strip()
        if t:
            blocks.append(LayoutBlock(kind="para", text=t, heading_path=list(path_now), page=page))
        buf.clear()

    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        m = heading_re.match(line.strip())
        if m:
            flush()
            level = len(m.group(1))
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = m.group(2).strip()
            path_now = [headings[k] for k in sorted(headings)]
            blocks.append(LayoutBlock(kind="heading", text=line.strip(),
                                      heading_path=list(path_now), page=page))
        elif line.strip().startswith("|"):
            flush()
            tbl_lines = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                tbl_lines.append(lines[i])
                i += 1
            blocks.append(LayoutBlock(kind="table", text="\n".join(tbl_lines), heading_path=list(path_now),
                                      table_struct=markdown_table_to_struct(tbl_lines), page=page))
            continue
        else:
            buf.append(line)
        i += 1
    flush()
    return LayoutDoc(engine=engine, blocks=blocks)


def _vlm_parse(raw: bytes, ext: str, tenant_id: int) -> LayoutDoc | None:
    """扫描件/图片 VLM 兜底：vision 路由键（Qwen3-VL-8B）→ markdown 结构。

    端点未登记/不可用 → None（调用方降级 rapid）；网络/推理异常同样降级并 note。
    本函数运行在线程池线程（parse_layout 的调用约定，同 infra.ocr）：asyncio.run 自起循环。"""
    try:
        import asyncio
        import base64

        from infra.llm_gateway import chat_completion

        b64 = base64.b64encode(raw).decode()
        mime = "image/png" if ext == "png" else "image/jpeg"
        result = asyncio.run(chat_completion(
            tenant_id=tenant_id, route_key="vision", agent_id="a5_bid",
            system="你是版面还原引擎。把图片中的版面还原为 markdown：标题用 #，表格用 | 分隔的 markdown 表格，正文保留段落。只输出 markdown。",
            user_content=f"![document](data:{mime};base64,{b64})",
            max_tokens=4000, temperature=0.0))
        return _markdown_blocks_to_layout(result.content, engine="vlm")
    except Exception:  # 端点未登记（candidates 空）/网络异常——降级保底，不中断解析主链
        return None


def _pdf_or_ocr_blocks(raw: bytes, ext: str, tenant_id: int) -> tuple[LayoutDoc, bool]:
    """pdf/图片：文本层 → VLM → RapidOCR 三级（返回 LayoutDoc 与「是否走了 OCR」）。"""
    from .tables import grid_text_to_struct

    if ext == "pdf":
        from modules.kb.parser import parse_pdf  # pypdf 文本层（复用既有实现）

        try:
            text = parse_pdf(raw, "doc.pdf")
        except Exception:
            text = ""
        pages = max(1, text.count("\f")) if text else 0
        if text.strip() and len(text) / pages >= 20:  # 平均每页 ≥20 字：文本层可用（bid/extract 同口径）
            return _markdown_blocks_to_layout(text, engine="text"), False
    # 扫描件/图片：首选 VLM（vision 路由），端点不可用降级 RapidOCR
    vlm = _vlm_parse(raw, ext, tenant_id)
    if vlm is not None:
        return vlm, True
    from infra.ocr import ocr_bytes

    try:
        ocr_text, _conf = ocr_bytes(raw, ext)
    except Exception as exc:  # 损坏图片/不支持的类型：空文档 + 降级显式（不中断调用方主链）
        return LayoutDoc(engine="rapid", blocks=[], degraded=True,
                         notes=[f"OCR 失败（{type(exc).__name__}）——文件损坏或类型不受支持，需人工处理"]), True
    lines = [l for l in ocr_text.splitlines() if l.strip()]
    # OCR 行文本按「2+ 空格对齐」尝试整页表格还原；不成表则按长度聚合为段落
    blocks: list[LayoutBlock] = []
    ts = grid_text_to_struct(lines) if len(lines) >= 2 else None
    if ts and ts["n_cols"] >= 2 and ts["n_rows"] >= 1:
        blocks.append(LayoutBlock(kind="table", text="\n".join(lines), table_struct=ts))
    else:
        for para in _reassemble(lines):
            blocks.append(LayoutBlock(kind="para", text=para))
    return LayoutDoc(engine="rapid", blocks=blocks, degraded=True,
                     notes=["rapid OCR 保底（vision 端点不可用）——降级显式标记"]), True


def _reassemble(lines: list[str], target: int = 200) -> list[str]:
    """OCR 行文本按目标长度聚合为段落（行间无语义边界，按长度组装防碎片）。"""
    paras, buf, size = [], [], 0
    for line in lines:
        buf.append(line)
        size += len(line)
        if size >= target:
            paras.append("\n".join(buf))
            buf, size = [], 0
    if buf:
        paras.append("\n".join(buf))
    return paras


def parse_layout(raw: bytes | str, ext: str, *, tenant_id: int = 0) -> LayoutDoc:
    """主入口：字节流/文本 → 版面化 LayoutDoc（引擎链降级显式）。

    ext ∈ {pdf, docx, md, txt, png, jpg, jpeg}；未知扩展按纯文本尝试。
    """
    ext = (ext or "").lower().lstrip(".")
    notes: list[str] = []
    # 1) paddle 完整版（显式 env + 包可用）——设计首选；环境未装配时降级并留痕
    if ext in {"pdf", "docx", *IMAGE_EXTS} and _paddle_enabled():
        try:
            blocks = _paddle_parse(raw if isinstance(raw, bytes) else raw.encode(), ext)
            return LayoutDoc(engine="paddle", blocks=blocks,
                             notes=notes or ["paddle PP-StructureV3 + PaddleOCR-VL-1.6"])
        except Exception as exc:
            notes.append(f"paddle 降级：{type(exc).__name__}")
    # 2) 纯文本/markdown 直通
    if ext in TEXT_EXTS:
        return _markdown_blocks_to_layout(raw if isinstance(raw, str) else raw.decode("utf-8", "ignore"),
                                          engine="text")
    # 3) docx：表格还原（修复 I6 缺口）
    if ext == "docx":
        from .docx_tables import docx_to_markdown

        md = docx_to_markdown(raw)  # 解析失败抛 ValueError → 调用方按损坏文件处置
        return _markdown_blocks_to_layout(md, engine="text")
    # 4) pdf/图片：文本层 → VLM → RapidOCR
    if isinstance(raw, str):
        raw = raw.encode()
    doc, _ocr = _pdf_or_ocr_blocks(raw, ext, tenant_id)
    doc.notes = notes + doc.notes
    return doc
