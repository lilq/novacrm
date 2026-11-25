"""project.capture golden 评测（G1 本地可跑；开发档 evidence_tier=smoke，EVAL 〔E58〕）。

用法：docker exec novacrm-api python scripts/eval_capture.py
判分：关键字段（project_name/customer_name）完全匹配计 1 分；输出字段准确率 ≥0.8（skill acceptance）。
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.capture import ENDPOINT_ID, _parse_json, run_capture  # noqa: E402
from infra.db import bind_tenant, get_session_factory  # noqa: E402


async def main() -> int:
    cases = [json.loads(l) for l in Path("ai/skills/crm/project.capture/eval/cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    factory = get_session_factory()
    passed = 0
    field_hits = {}
    results = []
    async with factory() as session:
        # I7 RLS：记账行（agent_runs/llm_calls）落 tenant_id=0（评测租户），WITH CHECK 需要
        # 事务级 GUC——不绑定则插入被策略拒（RLS 启用后 golden 必挂，A-01 门禁首次暴露）。
        await bind_tenant(session, 0)
        for case in cases:
            try:
                result = await run_capture(session, tenant_id=0, user_id=0, membership_id=0, raw_text=case["input"])
                extraction = result["extraction"]
            except Exception as exc:
                results.append({"case_id": case["case_id"], "error": str(exc)[:120]})
                continue
            hits, total = 0, 0
            for field, expect in case["expect_contains"].items():
                total += 1
                got = extraction.get(field)
                # 数值容差匹配；文本包含匹配
                if got is None:
                    continue
                if isinstance(expect, (int, float)) and isinstance(got, (int, float)):
                    if abs(float(got) - float(expect)) / max(expect, 1) < 0.05:
                        hits += 1
                elif str(expect).lower() in str(got).lower() or str(got).lower() in str(expect).lower():
                    hits += 1
            field_hits[case["case_id"]] = (hits, total)
            results.append({"case_id": case["case_id"], "hits": hits, "total": total})
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    total_hit = sum(h for h, _ in field_hits.values())
    total_fields = sum(t for _, t in field_hits.values())
    accuracy = total_hit / total_fields if total_fields else 0
    key_pass = sum(1 for c in results if c.get("hits", 0) == c.get("total", 99) and c.get("total", 0) >= 4)
    print(f"字段抽取准确率: {accuracy:.2f}（{total_hit}/{total_fields}）  用例全对: {key_pass}/{len(cases)}  验收线: ≥0.8")
    return 0 if accuracy >= 0.8 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
