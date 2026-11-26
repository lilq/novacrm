"""mail.draft golden 评测（C-R08；真模型：账龄分级语气/记忆偏好体现/数字照录/行动请求）。"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.skill_loader import get_skill  # noqa: E402
from infra.db import bind_tenant, get_session_factory  # noqa: E402
from modules.crm.draft_ai import draft_message  # noqa: E402

CASES_PATH = Path("ai/skills/crm/mail.draft/eval/cases.jsonl")


async def main() -> int:
    skill = get_skill("mail.draft")
    cases = [json.loads(l) for l in CASES_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    factory = get_session_factory()
    hit, total, results = 0, 0, []
    async with factory() as session:
        await bind_tenant(session, 0)
        for case in cases:
            inp, exp = case["input"], case.get("expect_contains", {})
            try:
                out = await draft_message(session, 0, scene=inp["scene"], factpack=inp["factpack"],
                                          memories=inp.get("memories") or [], tone=inp.get("tone", "专业"),
                                          skill_body=skill.body)
            except Exception as exc:
                results.append({"case_id": case["case_id"], "error": str(exc)[:100]})
                continue
            blob = f"{out['subject']}\n{out['body']}"
            checks = []
            if "scene_fit" in exp:
                checks.append(("scene_fit", exp["scene_fit"] in blob))
            if exp.get("amount_in_body"):
                amt = str(exp["amount_in_body"])
                checks.append(("amount_copied", amt in blob or f"{int(amt):,}" in blob))
            if exp.get("memory_used"):
                checks.append(("memory_reflected", bool(out["references"]["memory_ids"]) or
                               any(m["content"][:4] in blob for m in inp.get("memories") or [])))
            if exp.get("action"):
                checks.append(("action_request", any(k in blob for k in ("请", "烦请", "期待", "盼", "确认", "回复"))))
            h = sum(1 for _, ok in checks if ok)
            hit += h
            total += len(checks)
            results.append({"case_id": case["case_id"], "hits": h, "total": len(checks),
                            "miss": ",".join(n for n, ok in checks if not ok)})
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    acc = hit / total if total else 0
    print(f"起草断言准确率: {acc:.2f}（{hit}/{total}）  验收线: ≥0.8")
    return 0 if acc >= 0.8 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
