"""A2 立项管道 golden 评测（D-01；真模型：撞单三值判定/关联建议/缺失补全）。"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.skill_loader import get_skill  # noqa: E402
from infra.db import bind_tenant, get_session_factory  # noqa: E402
from infra.llm_gateway import chat_completion  # noqa: E402
from infra.llm_json import parse_json_object  # noqa: E402

CASES = Path("ai/skills/crm/lead.establish.followup/eval/cases.jsonl")


async def main() -> int:
    skill = get_skill("lead.establish.followup")
    cases = [json.loads(l) for l in CASES.read_text(encoding="utf-8").splitlines() if l.strip()]
    factory = get_session_factory()
    hit, total, results = 0, 0, []
    async with factory() as session:
        await bind_tenant(session, 0)
        for case in cases:
            inp, exp = case["input"], case.get("expect_contains", {})
            try:
                result = await chat_completion(tenant_id=0, kind="eval", route_key="*.evaluate", agent_id="a2_establish",
                                               skill_version="v2", system=skill.body,
                                               user_content=f"立项事实包：\n{json.dumps(inp, ensure_ascii=False)}\n按 rubric 输出 JSON。",
                                               response_json=True, max_tokens=600, temperature=0.2)
                out = parse_json_object(result.content) or {}
            except Exception as exc:
                results.append({"case_id": case["case_id"], "error": str(exc)[:100]})
                continue
            blob = json.dumps(out, ensure_ascii=False)
            checks = [("collision", exp["collision"] in blob or (exp["collision"] == "none" and "risk" not in blob and "similar" not in blob))]
            if exp.get("related_kw") and exp["related_kw"] != "无":
                checks.append(("related_kw", exp["related_kw"] in blob))
            if exp.get("missing_min"):
                mf = out.get("missing_to_fill") or []
                checks.append(("missing_min", len(mf) >= min(exp["missing_min"], 1)))
            h = sum(1 for _, ok in checks if ok)
            hit += h
            total += len(checks)
            results.append({"case_id": case["case_id"], "hits": h, "total": len(checks),
                            "miss": ",".join(n for n, ok in checks if not ok)})
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    acc = hit / total if total else 0
    print(f"A2 立项管道断言准确率: {acc:.2f}（{hit}/{total}）  验收线: ≥0.8")
    return 0 if acc >= 0.8 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
