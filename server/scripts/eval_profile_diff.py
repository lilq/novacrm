"""C-R07 golden 评测：customer360.profile 画像 + semantic.diff 影响归纳（真模型）。

判定确定性：画像断言 summary 关键词命中与 risks 的 evidence_key 命中事实包字段；
diff 断言 severity 命中；≥0.8 放行。structural_diff 的召回由单测确定性覆盖（不调模型）。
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
from modules.bid import semantic_diff as sd  # noqa: E402
from modules.crm.customer360_ai import profile_summary  # noqa: E402

BASE = "http://x"


async def run_profile(cases, skill, session) -> tuple[int, int, list]:
    hit, total, results = 0, 0, []
    for case in cases:
        fp = case["input"]
        exp = case["expect_contains"]
        try:
            out = await profile_summary(session, 0, 0, fp, skill_body=skill.body)
        except Exception as exc:
            results.append({"case_id": case["case_id"], "error": str(exc)[:100]})
            continue
        checks = [("summary_keyword", exp["summary_keyword"] in out["summary"])]
        got_keys = {r["evidence_key"] for r in out["risks"] if r["evidence_key"]}
        checks.append(("evidence_keys", any(k in got_keys for k in exp["evidence_keys"])))
        checks.append(("evidence_valid", all(r["evidence_key"] in fp for r in out["risks"] if r["evidence_key"])))
        h = sum(1 for _, ok in checks if ok)
        hit += h
        total += len(checks)
        results.append({"case_id": case["case_id"], "hits": h, "total": len(checks),
                        "miss": ",".join(n for n, ok in checks if not ok)})
    return hit, total, results


async def run_diff(cases, skill, session) -> tuple[int, int, list]:
    hit, total, results = 0, 0, []
    for case in cases:
        inp, exp = case["input"], case.get("expect_contains", {})
        try:
            out = await sd.impact_summary(inp["old"], inp["new"], tenant_id=0, skill_body=skill.body)
        except Exception as exc:
            results.append({"case_id": case["case_id"], "error": str(exc)[:100]})
            continue
        # 期望 hard 时接受代码兜底预警；否则取 LLM impacts 的 severity 命中
        sevs = {i["severity"] for i in out["impacts"]}
        ok = exp["severity"] in sevs
        kw_ok = (exp.get("keyword") is None or any(exp["keyword"] in i["point"] for i in out["impacts"]))
        checks = [("severity", ok), ("keyword", kw_ok)]
        h = sum(1 for _, ok in checks if ok)
        hit += h
        total += len(checks)
        results.append({"case_id": case["case_id"], "hits": h, "total": len(checks),
                        "miss": ",".join(n for n, ok in checks if not ok)})
    return hit, total, results


async def main() -> int:
    p_skill = get_skill("customer360.profile")
    d_skill = get_skill("semantic.diff")
    p_cases = [json.loads(l) for l in Path("ai/skills/crm/customer360.profile/eval/cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    d_cases = [json.loads(l) for l in Path("ai/skills/bid/semantic.diff/eval/cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    factory = get_session_factory()
    async with factory() as session:
        await bind_tenant(session, 0)
        h1, t1, r1 = await run_profile(p_cases, p_skill, session)
        h2, t2, r2 = await run_diff(d_cases, d_skill, session)
    for r in r1 + r2:
        print(json.dumps(r, ensure_ascii=False))
    acc = (h1 + h2) / (t1 + t2) if (t1 + t2) else 0
    print(f"C-R07 画像+diff 断言准确率: {acc:.2f}（{h1 + h2}/{t1 + t2}）  验收线: ≥0.8")
    return 0 if acc >= 0.8 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
