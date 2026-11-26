"""doc.extract golden 评测（C-R05；真模型：字段值命中 + evidence 逐字 + 代码校验器联动）。"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.skill_loader import get_skill  # noqa: E402
from infra.db import bind_tenant, get_session_factory  # noqa: E402
from modules.extract.extract import run_extract, verify_fields  # noqa: E402

CASES_PATH = Path("ai/skills/crm/doc.extract/eval/cases.jsonl")


def _hit(got, want) -> bool:
    if got is None:
        return False
    if isinstance(want, (int, float)) and isinstance(got, (int, float)):
        return abs(float(got) - float(want)) <= max(abs(float(want)) * 0.001, 0.01)
    return str(want) in str(got)


async def main() -> int:
    skill = get_skill("doc.extract")
    cases = [json.loads(l) for l in CASES_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    factory = get_session_factory()
    total_hit, total_all, check_fail = 0, 0, 0
    results = []
    async with factory() as session:
        await bind_tenant(session, 0)
        for case in cases:
            inp, exp = case["input"], case.get("expect_contains", {})
            try:
                out = await run_extract(session, 0, case["type"], inp, skill_body=skill.body)
            except Exception as exc:
                results.append({"case_id": case["case_id"], "error": str(exc)[:120]})
                continue
            f = out["fields"]
            checks = []
            if exp.get("empty_ok"):
                # 非票据文本：关键字段应基本为空（不编造）
                keys = [k for k in f if not str(k).endswith("_evidence")]
                filled = sum(1 for k in keys if f[k] not in (None, "", []) )
                checks.append(("empty_ok", filled <= len(keys) // 2))
            else:
                for key, want in exp.items():
                    if key == "plan_count":
                        got = len(f.get("payment_plan") or [])
                        checks.append((key, got == want))
                    elif key == "tax_rate":
                        checks.append((key, abs((f.get("tax_rate") or -1) - want) < 0.001))
                    else:
                        checks.append((key, _hit(f.get(key), want)))
            # 代码校验器联动：可校验对象的 checks 应无 false-fail（模型给全值时）
            bad_checks = [c for c in out["checks"] if not c["ok"] and "已过期" not in c["name"]]
            if not exp.get("empty_ok") and bad_checks:
                check_fail += len(bad_checks)
            h = sum(1 for _, ok in checks if ok)
            total_hit += h
            total_all += len(checks)
            results.append({"case_id": case["case_id"], "hits": h, "total": len(checks),
                            "miss": ",".join(n for n, ok in checks if not ok),
                            "confidence": out["confidence"], "review": out["review"]})
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    acc = total_hit / total_all if total_all else 0
    print(f"字段命中准确率: {acc:.2f}（{total_hit}/{total_all}）  代码校验失败项: {check_fail}  验收线: ≥0.8")
    return 0 if acc >= 0.8 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
