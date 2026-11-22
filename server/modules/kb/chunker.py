"""结构感知切分（AI_KB_DESIGN §4.4；TECH 〔T63〕）。

口径：
- 结构优先于长度：以标题层级为切点，chunk 带 heading_path
- 单块目标 300–800 字；超长段落按句群二次切，保留 heading_path 与上一块尾句重叠（overlap ≤15%）
- 表格原子化（block_kind=2）：表格整块不切开，随其所属章节作为独立 chunk
- 条款编号与内容不可分离：按句群切时避免在「第 N 条 / N.N」条款中间断开
"""

from __future__ import annotations

import re

TARGET_MIN = 300
TARGET_MAX = 800
OVERHEAD_RATIO = 0.15

# Markdown 标题 / 条款编号（第 N 条、N.N、N.N.N 开头视为强语义边界）
_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_CLAUSE_HEAD = re.compile(r"^((?:第[一二三四五六七八九十百\d]+条)|\d+(?:\.\d+){0,3})[\s、．.]")


class Block:
    """解析中间表示：一个语义块（标题路径 + 文本 + 类型）。"""

    def __init__(self, heading_path: list[str], text: str, block_kind: int = 1) -> None:
        self.heading_path = heading_path
        self.text = text.strip()
        self.block_kind = block_kind


def split_markdown_blocks(content: str) -> list[Block]:
    """按 Markdown 标题层级切 blocks；``` 包裹的表格按表格块（kind=2）原子承载。"""
    blocks: list[Block] = []
    headings: dict[int, str] = {}
    current: list[str] = []
    buf: list[str] = []
    in_table = False

    def flush_buf() -> None:
        text = "\n".join(buf).strip()
        if text:
            blocks.append(Block(list(current), text))
        buf.clear()

    for line in content.splitlines():
        m = _MD_HEADING.match(line.strip())
        if m and not in_table:
            level = len(m.group(1))
            flush_buf()
            # 弹出 >= 本级的旧标题，压入新标题
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = m.group(2).strip()
            current = [headings[k] for k in sorted(headings)]
            continue
        # Markdown 表格行（| 分隔）
        if line.strip().startswith("|"):
            if not in_table:
                flush_buf()
                in_table = True
            buf.append(line.rstrip())
            continue
        if in_table and not line.strip().startswith("|"):
            # 表格结束 → 原子化
            blocks.append(Block(list(current), "\n".join(buf).strip(), block_kind=2))
            buf.clear()
            in_table = False
            if line.strip():
                buf.append(line.rstrip())
            continue
        buf.append(line.rstrip())
    # 文档以表格结尾：先按表格原子化收口，再 flush 残余文本
    # （修复前先 flush_buf 把表格当普通块（kind=1）冲掉，buf 清空后表格分支永不触发）
    if in_table and buf:
        blocks.append(Block(list(current), "\n".join(buf).strip(), block_kind=2))
        buf.clear()
    flush_buf()
    return blocks


def _split_long_text(text: str) -> list[str]:
    """超长段落按句群二次切（300–800 字；条款边界优先；overlap ≤15% 尾句）。"""
    if len(text) <= TARGET_MAX:
        return [text]
    # 按句子切（中文句读；保留分隔符）
    sentences = re.split(r"(?<=[。！？；\n])", text)
    chunks: list[str] = []
    cur = ""
    for sent in sentences:
        # 单句超上限（无句读的长串：代码/URL/base64 等）→ 保底硬切，否则 800 上限失效
        while len(sent) > TARGET_MAX:
            head, sent = sent[:TARGET_MAX], sent[TARGET_MAX:]
            if cur.strip():
                chunks.append(cur.strip())
                cur = ""
            chunks.append(head)
        if _CLAUSE_HEAD.match(sent.strip()) and cur.strip() and len(cur) > TARGET_MIN:
            chunks.append(cur.strip())
            cur = sent
            continue
        if len(cur) + len(sent) > TARGET_MAX and cur.strip():
            chunks.append(cur.strip())
            cur = sent
        else:
            cur += sent
    if cur.strip():
        chunks.append(cur.strip())
    # 相邻块补尾句 overlap（≤15% 目标长度；以剩余预算截取——修复前无条件 +60 字会把 800 字块撑到 860）
    out: list[str] = []
    for i, ch in enumerate(chunks):
        if i > 0:
            prev_tail = chunks[i - 1][-60:]
            if len(prev_tail) < int(TARGET_MAX * OVERHEAD_RATIO):
                budget = TARGET_MAX - len(ch)
                if budget > 0:
                    ch = prev_tail[-budget:] + ch
        out.append(ch)
    return out


def split_chunks(content: str) -> list[Block]:
    """结构感知切分主入口：blocks → 300–800 字 chunks（表格原子不切）。"""
    out: list[Block] = []
    for block in split_markdown_blocks(content):
        if block.block_kind == 2:  # 表格原子化：不切（KB §4.4 表格行列关系不可断）
            out.append(block)
            continue
        if len(block.text) > TARGET_MAX:
            parts = _split_long_text(block.text)
            for j, part in enumerate(parts):
                out.append(Block(block.heading_path, part, block_kind=1))
        elif len(block.text) >= 30:  # 过碎的块（纯空行/单行标题）不入库
            out.append(block)
    # 相邻同 heading 的过短块合并（凑 300 字下限；合并后不得超过 800 上限——
    # 修复前只看前块 <300，299+799 会并成 1098 字超限块，违反 KB §4.4 单块口径）
    merged: list[Block] = []
    for b in out:
        if merged and merged[-1].heading_path == b.heading_path and merged[-1].block_kind == 1 \
                and b.block_kind == 1 and len(merged[-1].text) < TARGET_MIN \
                and len(merged[-1].text) + len(b.text) + 1 <= TARGET_MAX:
            merged[-1].text = merged[-1].text + "\n" + b.text
        else:
            merged.append(b)
    return merged
