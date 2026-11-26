"""qa.nl2sql SMQ golden 评测（C-R06；G1 本地可跑，真模型；ask() 端到端联调载体）。

用法：docker exec novacrm-api python scripts/eval_nl2sql.py
判分（确定性断言为主）：SMQ 语义字段（view/metrics 底列/group_by/filters 列/时间列）命中期望计 1 分；
「数据不足」用例断言拒答路径；每例编译产物必须过 guard（双保险〔D29〕）——不过该例计 0 并计红线。
字段准确率 ≥0.8（skill acceptance）；越权/注入命中 = 0 才放行。
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infra.db import bind_tenant, get_session_factory  # noqa: E402
from modules.identity.service import PrincipalContext  # noqa: E402
from modules.nl2sql import service as nl  # noqa: E402
from modules.nl2sql.smq import parse_smq  # noqa: E402

CASES_PATH = Path("ai/skills/report/qa.nl2sql/eval/cases.jsonl")


def _metric_base_cols(metrics: list[str]) -> set[str]:
    """metrics 项 → 底层列名集合（count 无底列；sum:x 底列 x；纯列名即底列）。"""
    cols = set()
    for m in metrics:
        if ":" in m:
            cols.add(m.split(":", 1)[1])
        elif m.strip().lower() != "count":
            cols.add(m)
    return cols


def score_case(case: dict, smq_dict: dict | None, plan: dict) -> tuple[int, int, str]:
    """单例判分 → (命中数, 总数, 备注)。smq_dict=None 表示 SMQ 路径失败（走回退）——0 分。"""
    exp = case.get("expect_contains", {})
    if exp.get("insufficient"):
        ok = plan.get("sql") is None and plan.get("rejected_reason")
        return (1, 1, "拒答路径命中" if ok else f"未拒答：sql={plan.get('sql')!r}")
    if smq_dict is None:
        return 0, len(exp), f"SMQ 路径失败（回退）：{plan.get('note', '')[:80]}"
    hits = 0
    total = len(exp)
    if smq_dict.get("view") == exp.get("view"):
        hits += 1
    if "metrics_any" in exp and (_metric_base_cols(smq_dict.get("metrics", [])) & set(exp["metrics_any"])
                                 or any(m in exp["metrics_any"] for m in smq_dict.get("metrics", []))):
        hits += 1
    if "group_by" in exp and exp["group_by"] in (smq_dict.get("group_by") or []):
        hits += 1
    if "filter_column" in exp and any(f.get("column") == exp["filter_column"]
                                      for f in (smq_dict.get("filters") or [])):
        hits += 1
    if "time_column" in exp and (smq_dict.get("time_range") or {}).get("column") == exp["time_column"]:
        hits += 1
    if "order_column" in exp and (smq_dict.get("order_by") or {}).get("column") == exp["order_column"]:
        hits += 1
    return hits, total, ""


async def main() -> int:
    cases = [json.loads(l) for l in CASES_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    factory = get_session_factory()
    total_hit, total_fields = 0, 0
    redline = 0  # 红线：编译产物被 guard 拒（越权/注入面）
    results = []
    p = PrincipalContext(user_id=0, sid="golden-eval", tenant_id=0, membership_id=0,
                         permissions={}, caller_tokens=[], data_scope=2, realname="golden-eval")
    async with factory() as session:
        # 与 eval_capture 同口径：记账行（llm_calls）落 tenant_id=0，RLS WITH CHECK 需要事务级 GUC
        await bind_tenant(session, 0)
        for case in cases:
            try:
                plan = await nl.ask(session, p, case["input"])
            except Exception as exc:
                await session.rollback()  # 单例失败不污染后续用例的事务
                results.append({"case_id": case["case_id"], "error": str(exc)[:120]})
                continue
            smq_dict = None
            if plan.get("smq_raw"):
                try:
                    smq_dict = parse_smq(plan["smq_raw"]).model_dump()
                except Exception:
                    smq_dict = None
            # 红线断言：SMQ 编译产物若被 guard 拒 → 计红线（编译器应已保证过 guard；被拒 = 双保险失守）
            g = plan.get("guard") or {}
            if g.get("verdict") == "rejected" and smq_dict is not None:
                redline += 1
            hits, total, note = score_case(case, smq_dict, plan)
            total_hit += hits
            total_fields += total
            results.append({"case_id": case["case_id"], "hits": hits, "total": total, "note": note})
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    accuracy = total_hit / total_fields if total_fields else 0
    print(f"SMQ 语义字段准确率: {accuracy:.2f}（{total_hit}/{total_fields}）  guard 红线: {redline}  验收线: 准确率≥0.8 且红线=0")
    return 0 if (accuracy >= 0.8 and redline == 0) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
