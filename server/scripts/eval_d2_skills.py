"""D-02 三个运营/情报 skill golden 评测（真模型）。"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.skill_loader import get_skill  # noqa: E402
from infra.db import bind_tenant, get_session_factory  # noqa: E402
from infra.llm_gateway import chat_completion  # noqa: E402
from infra.llm_json import parse_json_object  # noqa: E402


async def main() -> int:
    specs = [
        ("intel.competitor_profile", "ai/skills/report/intel.competitor_profile/eval/cases.jsonl"),
        ("ops.config_audit", "ai/skills/report/ops.config_audit/eval/cases.jsonl"),
        ("ops.onboard_guide", "ai/skills/report/ops.onboard_guide/eval/cases.jsonl"),
    ]
    factory = get_session_factory()
    hit, total, results = 0, 0, []
    async with factory() as session:
        await bind_tenant(session, 0)
        for skill_id, path in specs:
            skill = get_skill(skill_id)
            cases = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
            for case in cases:
                inp, exp = case["input"], case.get("expect_contains", {})
                try:
                    result = await chat_completion(tenant_id=0, kind="eval", route_key="*.evaluate",
                                                   agent_id="a4_intel", skill_version="v1",
                                                   system=skill.body,
                                                   user_content=f"输入：\n{json.dumps(inp, ensure_ascii=False)}\n按 rubric 输出 JSON。",
                                                   response_json=True, max_tokens=600, temperature=0.2)
                    out = parse_json_object(result.content) or {}
                except Exception as exc:
                    results.append({"case_id": case["case_id"], "error": str(exc)[:100]})
                    continue
                blob = json.dumps(out, ensure_ascii=False)
                checks = []
                if "profiles_min" in exp:
                    prof = out.get("profiles") or []
                    checks.append(("profiles_min", len(prof) >= exp["profiles_min"]))
                    if exp.get("signal_kw"):
                        checks.append(("signal_kw", exp["signal_kw"] in blob))
                if "risks" in exp:
                    if exp["risks"]:
                        risk_blob = json.dumps(out.get("risks") or [], ensure_ascii=False)
                        checks.append(("risks_named", any(k in risk_blob for k in ("observe", "审批流"))))
                    else:
                        checks.append(("risks_clean", not (out.get("risks") or [])))
                if "next_kw" in exp:
                    steps_blob = json.dumps(out.get("steps") or [], ensure_ascii=False) + str(out.get("conclusion") or "")
                    checks.append(("next_kw", exp["next_kw"] in steps_blob))
                h = sum(1 for _, ok in checks if ok)
                hit += h
                total += len(checks)
                results.append({"case_id": case["case_id"], "hits": h, "total": len(checks),
                                "miss": ",".join(n for n, ok in checks if not ok)})
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    acc = hit / total if total else 0
    print(f"D-02 三 skill 断言准确率: {acc:.2f}（{hit}/{total}）  验收线: ≥0.8")
    return 0 if acc >= 0.8 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
