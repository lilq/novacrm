"""表格结构化（C-R04）：markdown / 对齐文本表格 → table_struct（行列数组）。

table_struct 与招标/知识入库共用（KB chunker 的 block_kind=2 表格原子块、bid 抽取的
score_points 表）：`{"headers": [...], "rows": [[...], ...], "n_rows": R, "n_cols": C}`。
单元格一律 strip；空行/分隔行（---|---）不进 rows。
"""
from __future__ import annotations

import re

_MD_SEP_ROW = ("---", ":---", "---:", ":--:")
_GRID_SPLIT = re.compile(r"\s{2,}|\t+")


def _is_sep_row(cells: list[str]) -> bool:
    """markdown 表格的分隔行（|---|---|）。"""
    return bool(cells) and all(c.strip() in _MD_SEP_ROW or c.strip().strip(":") == "" for c in cells)


def _split_md_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def markdown_table_to_struct(lines: list[str]) -> dict | None:
    """连续 markdown 表格行 → table_struct；解析不出两列以上返回 None（不是表格）。"""
    rows_raw = [_split_md_row(l) for l in lines if l.strip().startswith("|")]
    rows_raw = [r for r in rows_raw if any(c for c in r) and not _is_sep_row(r)]
    if len(rows_raw) < 2 or max(len(r) for r in rows_raw) < 2:
        return None
    n_cols = max(len(r) for r in rows_raw)
    rows = [r + [""] * (n_cols - len(r)) for r in rows_raw]
    return {"headers": rows[0], "rows": rows[1:], "n_rows": len(rows) - 1, "n_cols": n_cols}


def grid_text_to_struct(lines: list[str]) -> dict | None:
    """对齐文本表格（招标文件常见：列间 2+ 空格）→ table_struct。

    启发式（确定性）：按 2+ 空格切列；行间列数一致（末行可缺列）才认定表格——
    正文段落的普通空格不分列，不会误判。"""
    parsed: list[list[str]] = []
    for line in lines:
        cells = [c.strip() for c in _GRID_SPLIT.split(line.rstrip()) if c.strip()]
        if cells:
            parsed.append(cells)
    if len(parsed) < 2 or max(len(r) for r in parsed) < 2:
        return None
    n_cols = max(len(r) for r in parsed)
    consistent = sum(1 for r in parsed if len(r) == n_cols)
    # 过半数行达到最大列数（且至少 2 行）才认定表格——防「一行多列 + 一行散排」假表格
    if consistent < 2 or consistent * 2 < len(parsed):
        return None
    rows = [r + [""] * (n_cols - len(r)) for r in parsed]
    return {"headers": rows[0], "rows": rows[1:], "n_rows": len(rows) - 1, "n_cols": n_cols}
