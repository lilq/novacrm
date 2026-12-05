"""标书版本语义 diff（C-R07；设计 v2.2 §5.5 版本差异——结构化 diff + LLM 影响归纳）。

差异召回率基线的确定性部分：structural_diff 用 difflib 段落对齐，**召回为确定性算法**
（增/删/改三态 + 原文片段），单测逐形态断言；影响归纳为 LLM（改动对废标风险/评分项的影响，
不重复列举 diff 原文）。落点：只读返回，审定仍由人。
"""
from __future__ import annotations

import difflib
import re

from infra.llm_gateway import chat_completion
from infra.llm_json import parse_json_object

ROUTE_KEY = "*.evaluate"
AGENT_ID = "a5_bid"
MIN_PARA_LEN = 12  # 短于该值的段落并进邻段（防标点碎片噪声）


def _paras(text: str) -> list[str]:
    """按空行切段落（结构感知——条款完整性保护同 chunker 思路）。"""
    raw = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    paras: list[str] = []
    for p in raw:
        if len(p) < MIN_PARA_LEN and paras:
            paras[-1] += "\n" + p
        else:
            paras.append(p)
    return paras


def structural_diff(old_text: str, new_text: str) -> dict:
    """结构化 diff（确定性）：段落级 added/removed/changed（SequenceMatcher 对齐）。"""
    old_p, new_p = _paras(old_text or ""), _paras(new_text or "")
    sm = difflib.SequenceMatcher(a=old_p, b=new_p, autojunk=False)
    changes: list[dict] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag == "delete":
            for k in range(i1, i2):
                changes.append({"op": "removed", "old": old_p[k][:300], "new": None})
        elif tag == "insert":
            for k in range(j1, j2):
                changes.append({"op": "added", "old": None, "new": new_p[k][:300]})
        else:  # replace → 逐对 changed（多对多各自成行）
            for k in range(max(i2 - i1, j2 - j1)):
                o = old_p[i1 + k] if i1 + k < i2 else None
                n = new_p[j1 + k] if j1 + k < j2 else None
                changes.append({"op": "changed", "old": (o or "")[:300] or None,
                                "new": (n or "")[:300] or None})
    return {"changes": changes[:40],
            "stats": {"added": sum(1 for c in changes if c["op"] == "added"),
                      "removed": sum(1 for c in changes if c["op"] == "removed"),
                      "changed": sum(1 for c in changes if c["op"] == "changed"),
                      "unchanged_ratio": round(sm.ratio(), 3)}}


def _clause_ids(text: str) -> set[str]:
    """文本中出现的条款号集合（第N条 / N.N）——删除关键条款的确定性预警依据。"""
    return set(re.findall(r"(第[一二三四五六七八九十百\d]+条|\d+(?:\.\d+){1,3})", text or ""))


async def impact_summary(old_text: str, new_text: str, *, tenant_id: int,
                         skill_body: str | None = None, skill_version: str = "v1",
                         skill_data_class: int | None = None) -> dict:
    """影响归纳（LLM）：改动对废标风险与评分项的影响——只归纳，不重复 diff 原文。"""
    diff = structural_diff(old_text, new_text)
    removed_clauses = _clause_ids(old_text or "") - _clause_ids(new_text or "")
    import json as _json

    system = skill_body or ("你是投标文件版本审查员。基于结构化差异输出影响归纳，严格输出 JSON："
                            '{"impact": [{"point": "影响说明", "severity": "hard|soft|info", '
                            '"kind": "risk|score|term"}]}。不重复差异原文；hard=改动触及硬性响应条款；'
                            "soft=影响评分项；info=常规修订。")
    diff_payload = _json.dumps({"stats": diff["stats"], "changes": diff["changes"][:12]}, ensure_ascii=False)
    user = (f"结构化差异（系统计算）：\n{diff_payload}\n\n"
            f"被删除的条款号（系统检测）：{sorted(removed_clauses) or '无'}\n\n"
            "输出影响归纳（1-5 条）。")
    result = await chat_completion(tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id=AGENT_ID,
                                   skill_version=skill_version, system=system, user_content=user,
                                   response_json=True, max_tokens=500, temperature=0.2,
                                   call_data_class=skill_data_class)
    parsed = parse_json_object(result.content) or {}
    impacts = []
    for it in (parsed.get("impact") or [])[:5]:
        if not isinstance(it, dict):
            continue
        sev = it.get("severity")
        impacts.append({"point": str(it.get("point") or "")[:200],
                        "severity": sev if sev in ("hard", "soft", "info") else "info",
                        "kind": it.get("kind") if it.get("kind") in ("risk", "score", "term") else "term"})
    # 确定性预警：关键条款被删 = hard（代码兜底，不依赖模型找全——同 C-R03 废标硬项思路）
    if removed_clauses and not any(i["severity"] == "hard" for i in impacts):
        impacts.insert(0, {"point": f"删除了条款号 {sorted(removed_clauses)[:5]}——确认是否为硬性响应条款",
                           "severity": "hard", "kind": "term"})
    return {"diff": diff, "impacts": impacts, "removed_clauses": sorted(removed_clauses),
            "model": result.model}


__all__ = ["structural_diff", "impact_summary"]
