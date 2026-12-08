"""D-05 五个补全项 skill golden 评测（真模型）。"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.skill_loader import get_skill  # noqa: E402
from infra.db import bind_tenant, get_session_factory  # noqa: E402
from infra.llm_gateway import chat_completion  # noqa: E402
from infra.llm_json import parse_json_object  # noqa: E402

SPECS = [
    ("approval.flow_draft", "ai/skills/approval/approval.flow_draft/eval/cases.jsonl"),
    ("perf.comment_draft", "ai/skills/crm/perf.comment_draft/eval/cases.jsonl"),
    ("customer.segment", "ai/skills/crm/customer.segment/eval/cases.jsonl"),
    ("report.attribution", "ai/skills/report/report.attribution/eval/cases.jsonl"),
    ("group.material_brief", "ai/skills/report/group.material_brief/eval/cases.jsonl"),
]


async def main() -> int:
    factory = get_session_factory()
    hit, total, results = 0, 0, []
    async with factory() as session:
        await bind_tenant(session, 0)
        for skill_id, path in SPECS:
            skill = get_skill(skill_id)
            cases = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
            for case in cases:
                inp, exp = case["input"], case.get("expect_contains", {})
                try:
                    result = await chat_completion(tenant_id=0, kind="eval", route_key="*.evaluate",
                                                   agent_id="a9_ops", skill_version="v1",
                                                   system=skill.body,
                                                   user_content=f"输入：\n{json.dumps(inp, ensure_ascii=False)}\n按 rubric 输出 JSON。",
                                                   response_json=True, max_tokens=600, temperature=0.2)
                    out = parse_json_object(result.content) or {}
                except Exception as exc:
                    results.append({"case_id": case["case_id"], "error": str(exc)[:100]})
                    continue
                blob = json.dumps(out, ensure_ascii=False)
                checks = []
                if "nodes_min" in exp:
                    nodes = out.get("nodes") or []
                    checks.append(("nodes_min", len(nodes) >= exp["nodes_min"]))
                    checks.append(("fields", all(str(n.get("approver") or "").strip() and str(n.get("name") or "").strip()
                                                 for n in nodes)))
                if "keyword" in exp:
                    checks.append(("keyword", exp["keyword"] in blob))
                if "risks" in exp:
                    rb = json.dumps(out.get("risks") or [], ensure_ascii=False)
                    checks.append(("risks", (any(k in rb for k in ("observe", "审批流"))) if exp["risks"] else not (out.get("risks") or [])))
                h = sum(1 for _, ok in checks if ok)
                hit += h
                total += len(checks)
                results.append({"case_id": case["case_id"], "hits": h, "total": len(checks),
                                "miss": ",".join(n for n, ok in checks if not ok)})
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    acc = hit / total if total else 0
    print(f"D-05 五能力断言准确率: {acc:.2f}（{hit}/{total}）  验收线: ≥0.8")
    return 0 if acc >= 0.8 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
