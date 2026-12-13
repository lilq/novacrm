"""CC11 词级 diff 与 hunk 采纳（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §3.6）。

- 中文按字符、英文/数字按词、空白/标点保留为 token——重构必须逐字一致；
- 基于标准库 difflib.SequenceMatcher（零新增依赖），输出 equal/insert/delete/replace；
- hunk = 连续非 equal 操作（附上下文），可逐 hunk 采纳/拒绝（拒绝保留旧文本）；
- 纯函数、无 IO，可单测；前端 DiffView 只消费本模块的返回结构。
"""
from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass

MAX_TEXT_CHARS = 200_000
CONTEXT_CHARS = 60

_TOKEN = re.compile(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+|\s+|[^\s\u4e00-\u9fffA-Za-z0-9_]+")


class DiffError(ValueError):
    pass


@dataclass
class DiffOp:
    op: str  # equal / insert / delete / replace
    old: str
    new: str
    old_start: int
    old_end: int
    new_start: int
    new_end: int
    hunk_id: int | None = None


@dataclass
class Hunk:
    id: int
    op: str
    old_text: str
    new_text: str
    context_before: str
    context_after: str


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall(text or "")


def _check(text: str, name: str) -> None:
    if len(text) > MAX_TEXT_CHARS:
        raise DiffError(f"{name} 超过 {MAX_TEXT_CHARS} 字符上限")


def diff_texts(old_text: str, new_text: str) -> dict:
    """返回 operations（含 hunk_id）、hunks 与统计；重构 = old_text/new_text 原文。"""
    old_text, new_text = old_text or "", new_text or ""
    _check(old_text, "old_text")
    _check(new_text, "new_text")
    old_tokens, new_tokens = tokenize(old_text), tokenize(new_text)
    matcher = difflib.SequenceMatcher(None, old_tokens, new_tokens, autojunk=False)
    ops: list[DiffOp] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        ops.append(DiffOp(
            op="equal" if tag == "equal" else tag,
            old="".join(old_tokens[i1:i2]), new="".join(new_tokens[j1:j2]),
            old_start=i1, old_end=i2, new_start=j1, new_end=j2))
    hunks: list[Hunk] = []
    idx = 0
    while idx < len(ops):
        if ops[idx].op == "equal":
            idx += 1
            continue
        start = idx
        old_parts: list[str] = []
        new_parts: list[str] = []
        while idx < len(ops) and ops[idx].op != "equal":
            old_parts.append(ops[idx].old)
            new_parts.append(ops[idx].new)
            idx += 1
        hunk_id = len(hunks)
        for op in ops[start:idx]:
            op.hunk_id = hunk_id
        before = ("".join(old_tokens[max(0, ops[start].old_start - 20):ops[start].old_start])
                  if ops[start].old_start > 0 else
                  "".join(new_tokens[max(0, ops[start].new_start - 20):ops[start].new_start]))
        after_idx = idx
        after = ""
        if after_idx < len(ops) and ops[after_idx].op == "equal":
            after = ops[after_idx].old[:40]
        old_text_h = "".join(old_parts)
        new_text_h = "".join(new_parts)
        op_kind = ("replace" if old_text_h and new_text_h
                   else "insert" if new_text_h else "delete")
        hunks.append(Hunk(id=hunk_id, op=op_kind, old_text=old_text_h, new_text=new_text_h,
                          context_before=before[-CONTEXT_CHARS:],
                          context_after=after[:CONTEXT_CHARS]))
    equal_tokens = sum(1 for o in ops if o.op == "equal" for _ in tokenize(o.new))
    total = len(old_tokens) + len(new_tokens)
    edits = sum(len(tokenize(o.old)) + len(tokenize(o.new)) for o in ops if o.op != "equal")
    stats = {
        "old_tokens": len(old_tokens), "new_tokens": len(new_tokens),
        "equal_tokens": equal_tokens, "edit_tokens": edits,
        "hunks": len(hunks), "similarity": round(2 * equal_tokens / total, 4) if total else 1.0,
        "edit_distance": edits,
    }
    return {"operations": [asdict(o) for o in ops],
            "hunks": [asdict(h) for h in hunks], "stats": stats}


def apply_hunks(old_text: str, new_text: str, rejected_hunks: list[int] | None = None) -> dict:
    """按 hunk 决策合成文本：拒绝的 hunk 回退旧文本，其余采纳新文本。"""
    rejected = set(int(x) for x in (rejected_hunks or []))
    diff = diff_texts(old_text, new_text)
    old_tokens, new_tokens = tokenize(old_text), tokenize(new_text)
    out: list[str] = []
    accepted = 0
    for op in diff["operations"]:
        if op["op"] == "equal":
            out.append(op["new"])
            continue
        if op["hunk_id"] in rejected:
            out.append(op["old"] if op["old"] else "")
        else:
            accepted += 1
            out.append(op["new"] if op["new"] else "")
    text = "".join(out)
    # 重构校验：所有 hunk 采纳 = new_text；全部拒绝 = old_text
    if not rejected and text != new_text:
        raise DiffError("diff 重构失败（全部采纳应等于新文本）")
    if rejected and len(rejected) >= diff["stats"]["hunks"] and text != old_text:
        raise DiffError("diff 重构失败（全部拒绝应等于旧文本）")
    return {"text": text, "accepted_ops": accepted, "rejected_hunks": sorted(rejected),
            "stats": diff["stats"],
            "provenance": {"pending_hunks": len(rejected),
                           "accepted_ratio": round(1 - len(rejected) / max(1, diff["stats"]["hunks"]), 3)}}


__all__ = ["DiffError", "MAX_TEXT_CHARS", "tokenize", "diff_texts", "apply_hunks"]
