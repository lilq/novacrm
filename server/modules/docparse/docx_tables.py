"""docx 解析 + 表格还原（C-R04；修复 I6 缺口「docx 解析不还原表格/样式」）。

zipfile + ElementTree 直读 word/document.xml（与 bid/extract 同思路，无 python-docx 依赖）：
- 正文段落 → markdown 行；标题样式（HeadingN/标题 N）→ markdown 标题（# 级联）
- w:tbl 表格 → markdown 表格行（| 分隔）——下游 chunker 据此出 block_kind=2 原子表格块，
  docparse 据此出 table_struct
"""
from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

_STYLE_HEADING = re.compile(r"^(?:Heading|标题)\s*(\d)$", re.I)


def _para_text(p: ElementTree.Element) -> str:
    return "".join(t.text or "" for t in p.iter(f"{_W}t")).strip()


def _para_markdown(p: ElementTree.Element) -> str | None:
    """段落 → markdown 行；标题样式映射为 # 级联（heading_path 由下游切分器继承）。"""
    text = _para_text(p)
    if not text:
        return None
    style = p.find(f"{_W}pPr/{_W}pStyle")
    if style is not None:
        m = _STYLE_HEADING.match(style.get(f"{_W}val", ""))
        if m:
            return f"{'#' * min(int(m.group(1)), 6)} {text}"
    return text


def _tbl_markdown(tbl: ElementTree.Element) -> list[str]:
    """w:tbl → markdown 表格行（首行表头 + 分隔行，供 chunker/tables 识别为表格）。"""
    rows: list[list[str]] = []
    for tr in tbl.iter(f"{_W}tr"):
        cells = ["".join(t.text or "" for t in tc.iter(f"{_W}t")).strip() for tc in tr.iter(f"{_W}tc")]
        if any(cells):
            rows.append(cells)
    if len(rows) < 2:
        return []
    n_cols = max(len(r) for r in rows)
    rows = [r + [""] * (n_cols - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + "|".join([" --- "] * n_cols) + "|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return lines


def docx_to_markdown(raw: bytes) -> str:
    """docx 字节流 → markdown 文本（正文 + 标题级联 + 表格还原）。解析失败抛 ValueError。"""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            xml = z.read("word/document.xml")
    except (KeyError, zipfile.BadZipFile) as exc:
        raise ValueError(f"docx 主部件缺失或损坏：{exc}") from exc
    root = ElementTree.fromstring(xml)
    body = root.find(f"{_W}body")
    lines: list[str] = []
    for child in body or ():
        if child.tag == f"{_W}p":
            md = _para_markdown(child)
            if md:
                lines.append(md)
        elif child.tag == f"{_W}tbl":
            lines.extend(_tbl_markdown(child))
    return "\n".join(lines)
