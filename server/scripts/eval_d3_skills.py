"""D-03 三个触发 skill golden 评测（真模型）：task.prepare / report.weekly / report.monthly_perf。"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.skill_loader import get_skill  # noqa: E402
from infra.db import bind_tenant, get_session_factory  # noqa: E402
from infra.llm_gateway import chat_completion  # noqa: E402
from infra.llm_json import parse_json_object  # noqa: E402


async def _one(session, skill, case, uid):
    fp = case["input"]
    exp = case.get("expect_contains", {})
    body = skill.body
    result = await chat_completion(tenant_id=0, kind="eval", route_key="*.evaluate", agent_id="a3_project",
                                   skill_version="v1", system=body,
                                   user_content=f"事实包：\n{json.dumps(fp, ensure_ascii=False)}\n按 rubric 输出 JSON。",
                                   response_json=True, max_tokens=600, temperature=0.2)
    out = parse_json_object(result.content) or {}
    blob = json.dumps(out, ensure_ascii=False)
    checks = [("keyword", exp["keyword"] in blob)]
    if exp.get("items_min") is not None:
        items = out.get("items") or []
        checks.append(("items_min", len(items) >= exp["items_min"]))
    if exp.get("zero_ok"):
        checks.append(("zero_ok", not (out.get("items") or [])))
    if exp.get("attribution_key"):
        checks.append(("attribution_key", exp["attribution_key"] in blob))
    if exp.get("low_name"):
        blob_low = json.dumps(out.get("members") or [], ensure_ascii=False)
        checks.append(("low_named", exp["low_name"] in blob_low))
    if exp.get("high_name"):
        blob_m = json.dumps(out.get("members") or [], ensure_ascii=False)
        checks.append(("high_named", exp["high_name"] in blob_m))
    h = sum(1 for _, ok in checks if ok)
    return h, len(checks), ",".join(n for n, ok in checks if not ok)


async def main() -> int:
    specs = [
        ("task.prepare", "ai/skills/crm/task.prepare/eval/cases.jsonl"),
        ("report.weekly", "ai/skills/report/report.weekly/eval/cases.jsonl"),
        ("report.monthly_perf", "ai/skills/report/report.monthly_perf/eval/cases.jsonl"),
    ]
    factory = get_session_factory()
    hit, total, results = 0, 0, []
    async with factory() as session:
        await bind_tenant(session, 0)
        for skill_id, path in specs:
            skill = get_skill(skill_id)
            cases = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
            for case in cases:
                try:
                    h, t, miss = await _one(session, skill, case, 0)
                except Exception as exc:
                    results.append({"case_id": case["case_id"], "error": str(exc)[:100]})
                    continue
                hit += h
                total += t
                results.append({"case_id": case["case_id"], "hits": h, "total": t, "miss": miss})
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    acc = hit / total if total else 0
    print(f"D-03 三 skill 断言准确率: {acc:.2f}（{hit}/{total}）  验收线: ≥0.8")
    return 0 if acc >= 0.8 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
