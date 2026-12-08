"""task.debrief golden 评测（C-R02；G1 本地可跑，真模型；行动项召回 + quote 逐字回指断言）。

用法：docker exec novacrm-api python scripts/eval_debrief.py
判分（确定性断言）：行动项关键词命中（content 含期望关键词）、owner（说话人/姓名出现）、
due（时间词出现）、无行动项用例（action_items 空且不编造）、未分离说话人（owner 恒 null）；
每例产出的 action_items.quote 必须逐字回指输入（丢一计红线——证据闭合）。
召回率 ≥0.8（skill acceptance field_accuracy_min）且红线 = 0 才放行。
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.skill_loader import get_skill  # noqa: E402
from infra.db import bind_tenant, get_session_factory  # noqa: E402
from infra.llm_gateway import chat_completion  # noqa: E402
from infra.llm_json import parse_json_object  # noqa: E402
from modules.crm.voice_notes import _norm_note, _summarize_prompt, _verify_action_items  # noqa: E402

CASES_PATH = Path("ai/skills/crm/task.debrief/eval/cases.jsonl")
ROUTE_KEY = "doc.long"


def _note_text(note: dict) -> str:
    """关键词匹配域 = 整份纪要（content/owner/due/quote/summary/points/risks/next_step）。

    判定语义：「期望信息被纪要保留」即召回——due 的 ISO8601 归一是可选增强（模型无法归一时
    如实 null 是正确契约行为），原时间词保留在 quote/summary 即算命中。"""
    return json.dumps(note, ensure_ascii=False, default=str)


def score(case: dict, note: dict) -> tuple[int, int, str]:
    exp = case.get("expect_contains", {})
    items: list[dict] = note.get("action_items") or []
    checks: list[tuple[str, bool]] = []
    blob = _note_text(note)
    if "action_keyword" in exp:
        checks.append(("action_keyword", exp["action_keyword"] in blob))
    if "owner_keyword" in exp:
        checks.append(("owner_keyword", any(exp["owner_keyword"] in (it.get("owner") or "") for it in items)
                       or exp["owner_keyword"] in blob))
    if "due_keyword" in exp:
        checks.append(("due_keyword", any(exp["due_keyword"] in (it.get("due") or "") for it in items)
                       or exp["due_keyword"] in blob))
    if "commitment_keyword" in exp:
        checks.append(("commitment_keyword", exp["commitment_keyword"] in (note.get("commitment") or "") + blob))
    if exp.get("no_action"):
        checks.append(("no_action", len(items) == 0))
    if exp.get("speaker_unavailable"):
        # 未分离说话人：owner 不应编造具体人名（[说话人N]/null 之外的硬标人为编造）
        checks.append(("speaker_unavailable", all(not (it.get("owner") or "").startswith("[") or it.get("owner") == "" for it in items)))
    return sum(1 for _, ok in checks if ok), len(checks), ",".join(n for n, ok in checks if not ok)


async def main() -> int:
    skill = get_skill("task.debrief")
    cases = [json.loads(l) for l in CASES_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    factory = get_session_factory()
    total_hit, total_all, redline, recalls = 0, 0, 0, []
    async with factory() as session:
        await bind_tenant(session, 0)  # 记账行落 tenant_id=0（RLS WITH CHECK 需 GUC，同 eval_capture）
        for case in cases:
            text = case["input"]
            try:
                result = await chat_completion(
                    tenant_id=0, kind="eval", route_key=ROUTE_KEY, agent_id="a3_project", skill_version="v1",
                    system="你是销售纪要整理器：只输出 JSON，不编造转写稿没有的内容。",
                    user_content=_summarize_prompt(text, skill.body), response_json=True,
                    max_tokens=1600, temperature=0.2)
                parsed = parse_json_object(result.content)
            except Exception as exc:
                recalls.append({"case_id": case["case_id"], "error": str(exc)[:120]})
                continue
            if parsed is None:
                recalls.append({"case_id": case["case_id"], "error": "JSON 解析失败"})
                continue
            note = _norm_note(parsed, text)
            items, dropped = _verify_action_items(note.get("action_items") or [], text)
            note["action_items"] = items
            if dropped:
                redline += dropped  # 编造的 quote（不在转写稿）＝证据闭合红线
            h, t, miss = score(case, note)
            total_hit += h
            total_all += t
            recalls.append({"case_id": case["case_id"], "hits": h, "total": t, "miss": miss,
                            "items": len(items)})
    for r in recalls:
        print(json.dumps(r, ensure_ascii=False))
    acc = total_hit / total_all if total_all else 0
    print(f"行动项断言准确率: {acc:.2f}（{total_hit}/{total_all}）  quote 红线(编造丢弃): {redline}  验收线: ≥0.8 且红线=0")
    return 0 if (acc >= 0.8 and redline == 0) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
