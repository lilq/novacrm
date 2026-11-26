"""C-R04 docparse 单测：表格结构化 / docx 表格还原 / 引擎链降级显式 / 60 例集资产齐备。"""
from __future__ import annotations

import json
import zipfile
from io import BytesIO
from pathlib import Path

from modules.docparse import parse_layout
from modules.docparse.docx_tables import docx_to_markdown
from modules.docparse.tables import grid_text_to_struct, markdown_table_to_struct


def test_markdown_table_struct_headers_rows_and_sep_row_skip():
    lines = ["| 类别 | 等级 |", "|---|---|", "| 幕墙 | 一级 |", "| 门窗 | 二级 |"]
    ts = markdown_table_to_struct(lines)
    assert ts["headers"] == ["类别", "等级"] and ts["n_rows"] == 2 and ts["n_cols"] == 2
    assert ts["rows"][1][1] == "二级"


def test_grid_text_struct_requires_consistent_columns():
    """对齐文本表格：列间 2+ 空格切列；正文单空格不误判；列数不一致拒。"""
    ts = grid_text_to_struct(["序号  材料  规格", "1  铝型材  6063-T5", "2  玻璃  6+12A+6"])
    assert ts and ts["n_cols"] == 3 and ts["rows"][0][1] == "铝型材"
    assert grid_text_to_struct(["这是普通段落文本 有一句话。", "另一行 也是普通文本"]) is None  # 单空格不切
    assert grid_text_to_struct(["a  b  c", "只有一列"]) is None


def _minimal_docx(paragraphs: list[tuple[str, str]], table_rows: list[list[str]]) -> bytes:
    """现场构造最小 docx（word/document.xml：段落 + 表格）——无 python-docx 依赖。"""
    body = []
    for style, text in paragraphs:
        ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        body.append(f"<w:p>{ppr}<w:r><w:t>{text}</w:t></w:r></w:p>")
    if table_rows:
        trs = "".join(
            "<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>" for c in row) + "</w:tr>"
            for row in table_rows)
        body.append(f"<w:tbl>{trs}</w:tbl>")
    xml = ("<?xml version='1.0'?>"
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f"<w:body>{''.join(body)}</w:body></w:document>")
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<?xml version='1.0'?><Types/>")
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def test_docx_table_restoration_and_heading_style():
    """docx 表格还原（I6 缺口修复）：w:tbl → markdown 表格行；标题样式 → # 级联。"""
    raw = _minimal_docx(
        [("Heading1", "招标文件"), (None, "正文段落。"), ("Heading2", "评分标准")],
        [["评分项", "分值"], ["技术方案", "40"], ["报价", "35"]])
    md = docx_to_markdown(raw)
    assert "# 招标文件" in md and "## 评分标准" in md and "正文段落。" in md
    assert "| 评分项 | 分值 |" in md and "| 技术方案 | 40 |" in md
    doc = parse_layout(raw, "docx")
    tables = [b for b in doc.blocks if b.kind == "table"]
    assert len(tables) == 1 and tables[0].table_struct["n_cols"] == 2
    assert tables[0].table_struct["rows"][0][1] == "40"
    assert tables[0].heading_path and "评分标准" in tables[0].heading_path  # 表格继承所属章节标题栈


def test_layout_markdown_heading_blocks_and_atomic_table():
    md = "# 招标文件\n## 项目概况\n面积12000平米。\n| 序号 | 材料 |\n|---|---|\n| 1 | 铝型材 |\n## 评分\n按分值打分。"
    doc = parse_layout(md, "md")
    kinds = [b.kind for b in doc.blocks]
    assert kinds == ["heading", "heading", "para", "table", "heading", "para"]
    tbl = doc.blocks[3]
    assert tbl.table_struct["rows"] == [["1", "铝型材"]]
    assert tbl.heading_path == ["招标文件", "项目概况"]


def test_engine_chain_degrades_explicitly_for_scan():
    """扫描件通道：vision 端点未登记 → rapid 保底且 degraded=True + note 显式（不静默）。"""
    doc = parse_layout(b"\x89PNG fake-image-bytes", "png", tenant_id=0)
    assert doc.engine in ("rapid", "vlm")  # 环境无 vision 端点 → rapid 保底
    if doc.engine == "rapid":
        assert doc.degraded is True and doc.notes  # 降级显式标记


def test_docparse_case_set_loads_sixty():
    """60 例集资产齐备（30 表格 + 30 切分）——eval_docparse.py 的输入契约。"""
    cases = [json.loads(l) for l in Path("ai/evals/docparse/cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(cases) == 60
    assert sum(1 for c in cases if c["type"] == "table") == 30
    assert sum(1 for c in cases if c["type"] == "split") == 30
