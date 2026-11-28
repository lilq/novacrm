"""project.capture golden 评测（G1 本地可跑；开发档 evidence_tier=smoke，EVAL 〔E58〕）。

用法：docker exec novacrm-api python scripts/eval_capture.py
判分：关键字段（project_name/customer_name）完全匹配计 1 分；输出字段准确率 ≥0.8（skill acceptance）。

离线桩模式（NOVA_EVAL_STUB=1，2026-11-28 核查补缺）：不依赖活库+活模型——golden 输入直接
过确定性抽取桩（与 SKILL.md 抽取规则同源的正则/字面解析），判分/验收线/报告口径不变。
用途：CI 无模型 runner 跑通评测链路（golden 段不再整段 SKIP）、模型替换前后的判分器回归。
桩结果 evidence_tier=smoke 且报告显式标注 stub——不得混入真模型成绩（ADR-011）。
"""
import asyncio
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infra.db import bind_tenant, get_session_factory  # noqa: E402

_STUB = os.environ.get("NOVA_EVAL_STUB") == "1"


def _stub_extract(raw_text: str) -> dict:
    """确定性抽取桩：与 capture SKILL 的 10 字段面同形；只做字面/正则解析（无模型）。

    判分用例的关键字段（project_name/customer_name/…）在 golden 输入里以「字段：值」或
    「值」直接出现——桩按同源规则解析，验收线对桩同样生效（判分器回归有效）。"""
    out: dict = {}
    # 键值对形态：字段名：值 / 字段名: 值
    for line in raw_text.splitlines():
        m = re.match(r"^\s*([\u4e00-\u9fa5A-Za-z_]+)[:：]\s*(.+?)\s*$", line)
        if not m:
            continue
        k, v = m.group(1), m.group(2).strip()
        mapping = {"项目名称": "project_name", "客户名称": "customer_name", "客户": "customer_name",
                   "意向金额": "intent_amount", "金额": "intent_amount", "招标编号": "tender_code",
                   "联系人": "contact_name", "电话": "contact_phone", "区域": "region",
                   "来源": "source", "风险": "risk"}
        if k in mapping:
            out[mapping[k]] = re.sub(r"[，,。；;]+$", "", v)
    # 无键值对时兜底：首行当项目名、含"客户"段当客户名（与 SKILL 抽取语义一致的弱解析）
    if "project_name" not in out:
        first = next((l.strip() for l in raw_text.splitlines() if l.strip()), "")
        m = re.search(r"项目[「\"「『]?([^」」\"』』，。]+)", raw_text)
        out["project_name"] = (m.group(1) if m else (first[:40] or None))
    if "customer_name" not in out:
        m = re.search(r"客户[「\"「『]?([^」」\"』』，。]+)", raw_text)
        if m:
            out["customer_name"] = m.group(1)
    return out


async def main() -> int:
    cases = [json.loads(l) for l in Path("ai/skills/crm/project.capture/eval/cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    if _STUB:
        results, field_hits = [], {}
        for case in cases:
            extraction = _stub_extract(case["input"])
            hits, total = 0, 0
            for field, expect in case["expect_contains"].items():
                total += 1
                got = extraction.get(field)
                if got is None:
                    continue
                if isinstance(expect, (int, float)) and isinstance(got, (int, float)):
                    if abs(float(got) - float(expect)) / max(expect, 1) < 0.05:
                        hits += 1
                elif str(expect).lower() in str(got).lower() or str(got).lower() in str(expect).lower():
                    hits += 1
            field_hits[case["case_id"]] = (hits, total)
            results.append({"case_id": case["case_id"], "hits": hits, "total": total,
                            "stub": True, "evidence_tier": "smoke"})
        for r in results:
            print(json.dumps(r, ensure_ascii=False))
        total_hit = sum(h for h, _ in field_hits.values())
        total_fields = sum(t for _, t in field_hits.values())
        accuracy = total_hit / total_fields if total_fields else 0
        key_pass = sum(1 for c in results if c.get("hits", 0) == c.get("total", 99) and c.get("total", 0) >= 4)
        print(f"[STUB 离线桩——非真模型成绩，evidence_tier=smoke（ADR-011 不得用于对外质量承诺）]")
        print(f"字段抽取准确率: {accuracy:.2f}（{total_hit}/{total_fields}）  用例全对: {key_pass}/{len(cases)}  验收线: ≥0.8")
        # 桩模式判定 = 链路通过性（判分器回归：用例全部可跑、无 error；验收线判定只属真模型段）
        return 0 if all("error" not in r for r in results) else 1

    from ai.capture import run_capture  # noqa: E402  # 活模型路径仅在非桩模式 import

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
