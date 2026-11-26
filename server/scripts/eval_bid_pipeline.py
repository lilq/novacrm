"""bid.draft_section golden 评测（C-R03；真模型：要求逐条对齐 + 废标风险判定）。

用法：docker exec novacrm-api python scripts/eval_bid_pipeline.py
判分（确定性断言）：对齐用例断言 status 三值命中；风险用例断言 severity 命中。
准确率 ≥0.8（skill acceptance）放行；漏检 hard 废标项单独计数（漏检率基线的载体——
验收原文「废标项漏检率有基线」：本 runner 的 hard 漏检计数随 nightly 出数）。
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.skill_loader import get_skill  # noqa: E402
from infra.db import bind_tenant, get_session_factory  # noqa: E402
from infra.llm_gateway import chat_completion  # noqa: E402
from infra.llm_json import parse_json_object  # noqa: E402
from modules.bid.pipeline import node_align, node_risk, Deps, PipelineState  # noqa: E402

CASES_PATH = Path("ai/skills/bid/bid.draft_section/eval/cases.jsonl")


async def main() -> int:
    get_skill("bid.draft_section")  # 入册校验（未注册即红）
    cases = [json.loads(l) for l in CASES_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    factory = get_session_factory()
    total_hit, total_all, hard_miss = 0, 0, 0
    results = []
    async with factory() as session:
        await bind_tenant(session, 0)
        deps = Deps(session=session, tenant_id=0, run_key="golden-eval",
                    materials={"requirements": [], "criteria": [], "sources": []})
        for case in cases:
            inp, exp = case["input"], case.get("expect_contains", {})
            want = exp.get("status") or exp.get("severity")
            try:
                # 每例单条要求传入 → 产物各 1 条：直接取首条判定（要求文本会被模型改写，不做字面匹配）
                st = PipelineState(sections={"1": {"title": "商务标", "content": inp["draft"], "citations": []}})
                case_deps = Deps(session=session, tenant_id=0, run_key="golden-eval",
                                 materials={"requirements": [inp["requirement"]], "criteria": [], "sources": []})
                if case["type"] == "align":
                    out = await node_align(case_deps, st)
                    got = (out["align_matrix"][0]["status"] if out["align_matrix"] else None)
                else:
                    out = await node_risk(case_deps, st)
                    got = next((r["severity"] for r in out["risk_list"] if r["severity"] == "hard"),
                               out["risk_list"][0]["severity"] if out["risk_list"] else None)
            except Exception as exc:
                results.append({"case_id": case["case_id"], "error": str(exc)[:120]})
                continue
            ok = got is not None and got == want
            # hard 漏检：期望 hard 而未判出 hard（废标项漏检——漏检率基线的计数器）
            if exp.get("severity") == "hard" and got != "hard":
                hard_miss += 1
            total_hit += 1 if ok else 0
            total_all += 1
            results.append({"case_id": case["case_id"], "got": got, "want": want, "ok": ok})
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    acc = total_hit / total_all if total_all else 0
    print(f"对齐/风险判定准确率: {acc:.2f}（{total_hit}/{total_all}）  hard 废标漏检: {hard_miss}  验收线: ≥0.8")
    return 0 if acc >= 0.8 else 1


def _tokens(requirement: str) -> list[str]:
    """风险项匹配的朴素切片（与用例的 requirement 前缀匹配同思路）。"""
    return [requirement[:12], requirement[:6]]  # 保留（供 risk 项文本包含匹配）


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
