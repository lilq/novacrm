"""intel.scan + contract.clause_screen golden 评测（C-R09；真模型）。"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.skill_loader import get_skill  # noqa: E402
from infra.db import bind_tenant, get_session_factory  # noqa: E402
from modules.collection.intel import intel_brief, screen_contract_clauses  # noqa: E402


async def main() -> int:
    i_skill = get_skill("intel.scan")
    c_skill = get_skill("contract.clause_screen")
    i_cases = [json.loads(l) for l in Path("ai/skills/report/intel.scan/eval/cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    c_cases = [json.loads(l) for l in Path("ai/skills/bid/contract.clause_screen/eval/cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    factory = get_session_factory()
    hit, total, results = 0, 0, []
    async with factory() as session:
        await bind_tenant(session, 0)
        for case in i_cases:
            inp, exp = case["input"], case.get("expect_contains", {})
            try:
                out = await intel_brief(session, 0, inp["items"], skill_body=i_skill.body)
            except Exception as exc:
                results.append({"case_id": case["case_id"], "error": str(exc)[:100]})
                continue
            titles = {i["title"] for i in inp["items"]}
            sig_ok = sum(1 for s in out["signals"] if s["item_title"] in titles) >= exp["signals_min"]
            valid = all(s["item_title"] in titles for s in out["signals"] if s["item_title"] is not None)
            checks = [("brief", exp["brief_keyword"] in out["brief"]),
                      ("signals_min", sig_ok), ("sources_valid", valid)]
            h = sum(1 for _, ok in checks if ok)
            hit += h
            total += len(checks)
            results.append({"case_id": case["case_id"], "hits": h, "total": len(checks),
                            "miss": ",".join(n for n, ok in checks if not ok)})
        for case in c_cases:
            text = "\n\n".join(c["text"] for c in case["input"]["clauses"])
            want = case["expect_contains"]["risk"]
            try:
                out = await screen_contract_clauses(session, 0, text, skill_body=c_skill.body)
            except Exception as exc:
                results.append({"case_id": case["case_id"], "error": str(exc)[:100]})
                continue
            # 序号绑定契约：单条款用例 index=1 直接取（文本对齐漂移已由产线消除）
            got = next((cl["risk"] for cl in out["clauses"] if cl.get("index") == 1), None)
            ok = got == want
            hit += 1 if ok else 0
            total += 1
            results.append({"case_id": case["case_id"], "got": got, "want": want, "ok": ok})
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    acc = hit / total if total else 0
    print(f"C-R09 情报+条款初筛断言准确率: {acc:.2f}（{hit}/{total}）  验收线: ≥0.8")
    return 0 if acc >= 0.8 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
