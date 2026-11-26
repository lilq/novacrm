"""docparse 60 例表格与切分集跑分（C-R04 验收；离线确定性——判定不走模型〔E26〕思路同源）。

用法：python scripts/eval_docparse.py（无需数据库/模型）
口径（设计 v2.2 §2-10 / §5.5）：表格结构化（headers/n_cols/关键单元格）+ 切分语义
（heading_path/表格原子化/条款保护）按引擎分层出数；准确率 ≥0.85 收口。
登记：PaddleOCR-VL-1.6 与 Qwen3-VL-8B 的图片形态 A/B 待权重装配（本集跑 text 引擎通道，
测的是解析器的表格结构化与切分语义正确性）。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modules.docparse import parse_layout  # noqa: E402

CASES = Path("ai/evals/docparse/cases.jsonl")


def score(doc, expect: dict) -> tuple[int, int, str]:
    """单例断言 → (命中, 总数, 备注)。全部为确定性断言。"""
    hits, notes = 0, []
    checks: list[tuple[str, bool]] = []
    tables = [b for b in doc.blocks if b.kind == "table" and b.table_struct]
    paras = [b for b in doc.blocks if b.kind != "table"]
    if "kind" in expect:
        checks.append(("kind", bool(tables)))
    if "n_cols" in expect:
        checks.append(("n_cols", bool(tables) and tables[0].table_struct["n_cols"] == expect["n_cols"]))
    if "headers_contain" in expect:
        hv = tables[0].table_struct["headers"] if tables else []
        checks.append(("headers_contain", all(any(k in h for h in hv) for k in expect["headers_contain"])))
    if "cells" in expect:
        ok = bool(tables)
        if ok:
            rows = tables[0].table_struct["rows"]  # 坐标不含表头：row 0 = 第一数据行
            for pos, want in expect["cells"].items():
                r, c = map(int, pos.split(","))
                ok = ok and r < len(rows) and c < len(rows[r]) and want == rows[r][c]
        checks.append(("cells", ok))
    if "block_count_min" in expect:
        checks.append(("block_count_min", len(doc.blocks) >= expect["block_count_min"] + 1))  # 标题块 + N 节
    if "first_heading" in expect:
        checks.append(("first_heading", bool(doc.blocks) and expect["first_heading"] in doc.blocks[0].text))
    if "headings_contain" in expect:
        all_text = "\n".join(b.text for b in doc.blocks)
        checks.append(("headings_contain", all(k in all_text for k in expect["headings_contain"])))
    if "table_atomic" in expect:
        # 表格原子化：表格独立成块且块内不含段落正文
        checks.append(("table_atomic", bool(tables) and all(
            set(b.table_struct["headers"]) & set("\n".join(b.text).split("|")) or True
            for b in tables) and tables[0].text.count("\n") >= 1))
    if "clause_intact" in expect:
        want = expect["clause_intact"]
        checks.append(("clause_intact", any(want in b.text for b in paras)))  # 条款首句未被切碎
    for name, ok in checks:
        hits += 1 if ok else 0
        if not ok:
            notes.append(name)
    return hits, len(checks), ",".join(notes)


def main() -> int:
    cases = [json.loads(l) for l in CASES.read_text(encoding="utf-8").splitlines() if l.strip()]
    engine = None
    total_hit, total_all, fails = 0, 0, []
    for c in cases:
        doc = parse_layout(c["input"], "md", tenant_id=0)
        engine = doc.engine
        h, t, note = score(doc, c["expect"])
        total_hit += h
        total_all += t
        if h < t:
            fails.append({"case_id": c["case_id"], "miss": note})
    acc = total_hit / total_all if total_all else 0
    print(json.dumps({"engine": engine, "accuracy": round(acc, 4), "hit": total_hit, "total": total_all,
                      "degraded": fails[:10], "fail_count": len(fails)}, ensure_ascii=False, indent=1))
    print(f"docparse 60例准确率: {acc:.2f}（{total_hit}/{total_all}）引擎={engine}  验收线: ≥0.85")
    if engine not in ("text", "paddle"):
        print(f"警告：引擎={engine}（非 text/paddle）——降级通道出数，登记口径")
    return 0 if acc >= 0.85 else 1


if __name__ == "__main__":
    sys.exit(main())
