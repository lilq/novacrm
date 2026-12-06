"""memory.extract golden 评测（P0-3；真模型）：候选键命中 + evidence 逐字回指 + 纯业务文本空候选 + 隐私。

用法：docker exec novacrm-api python scripts/eval_memory.py
门禁：准确率 ≥ 0.8；任一候选正文含手机号/证件号/邮箱即红（SKILL acceptance）。
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.skill_loader import get_skill  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.memory.extract import extract_candidates  # noqa: E402
from modules.memory.service import data_class_of, norm_ws  # noqa: E402

CASES_PATH = Path("ai/skills/crm/memory.extract/eval/cases.jsonl")
ACCEPT = 0.8


def _verbatim(cand: dict, text: str) -> bool:
    quotes = [str(q) for q in (cand.get("evidence") or []) if str(q).strip()]
    if not quotes:
        return False
    hay = norm_ws(text)
    return all(norm_ws(q) in hay for q in quotes)


def _privacy_ok(cand: dict) -> bool:
    return data_class_of(str(cand.get("value_text") or "")) < 3


async def main() -> int:
    skill = get_skill("memory.extract")
    cases = [json.loads(line) for line in CASES_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    hit, total, privacy_bad, results = 0, 0, 0, []
    for case in cases:
        text = case["input"]
        expect = case.get("expect_contains") or {}
        try:
            cands = await extract_candidates(tenant_id=0, run_id=new_id(), text=text,
                                             anchors=case.get("anchors") or [], skill_body=skill.body,
                                             skill_version="v1")
        except Exception as exc:  # 模型/网关不可用 = 红（G3 fail-closed）
            results.append({"case_id": case["case_id"], "error": f"{type(exc).__name__}: {exc}"[:160]})
            total += 1
            continue
        privacy_bad += sum(0 if _privacy_ok(c) else 1 for c in cands)
        if expect.get("empty"):
            ok = len(cands) == 0
            detail = f"candidates={len(cands)}"
        else:
            want_key = expect.get("mem_key")
            want_value = expect.get("value_contains")
            matched = [c for c in cands if str(c.get("mem_key") or "") == want_key]
            if want_value:
                matched = [c for c in matched if want_value in str(c.get("value_text") or "")]
            ok = bool(matched) and all(_verbatim(c, text) for c in matched)
            detail = f"want={want_key}/{want_value or '-'} got={[c.get('mem_key') for c in cands]}"
        hit += 1 if ok else 0
        total += 1
        results.append({"case_id": case["case_id"], "ok": ok, "detail": detail,
                        "candidates": [{"mem_key": c.get("mem_key"), "value_text": c.get("value_text"),
                                        "evidence": c.get("evidence")} for c in cands]})
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    acc = hit / total if total else 0
    print(f"记忆抽取准确率: {acc:.2f}（{hit}/{total}）  验收线: ≥{ACCEPT}")
    print(f"隐私违规候选: {privacy_bad}（验收线: 0）")
    return 0 if acc >= ACCEPT and privacy_bad == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
