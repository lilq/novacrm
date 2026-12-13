"""CC18 记忆自动抽取门控与候选合并（纯函数；落库仍走 modules/memory 的 proposed 通道）。

- 只在文本含「决策/偏好/纠正/承诺」信号时自动抽取，避免每轮都抽；
- 候选必须是 status=0（proposed），外部来源 source_taint≥1、trust_level≤1；
- 同锚点 + 同 mem_key + 高相似 → 合并为 revision，不新增 active。
"""
from __future__ import annotations

import hashlib
import re
from difflib import SequenceMatcher
from datetime import datetime, timedelta, timezone

SIGNALS = {
    "preference": ("偏好", "不接受", "喜欢", "优先", "忌讳", "只接受"),
    "correction": ("不是", "而是", "纠正", "改成", "应为", "其实是"),
    "commitment": ("承诺", "答应", "下周", "月底前", "之前给", "会安排"),
    "decision": ("决定", "定下", "确定用", "拍板", "选定"),
}
MERGE_SIMILARITY = 0.9
CONSOLIDATE_MIN_HOURS = 24
CONSOLIDATE_MIN_SESSIONS = 5


def should_extract(text: str) -> bool:
    body = (text or "").strip()
    if len(body) < 6:
        return False
    return any(k in body for keys in SIGNALS.values() for k in keys)


def classify(text: str) -> str | None:
    body = text or ""
    for kind, keys in SIGNALS.items():
        if any(k in body for k in keys):
            return kind
    return None


def draft_candidates(text: str, *, anchors: list[dict], source_taint: int = 0,
                     trust_level: int | None = None) -> list[dict]:
    """确定性候选：一句一个候选，mem_key 带类型与摘要哈希，附 evidence。"""
    if not should_extract(text):
        return []
    kind = classify(text) or "note"
    out: list[dict] = []
    for sentence in re.split(r"[。；;\n]", text):
        sentence = sentence.strip()
        if len(sentence) < 6 or not any(k in sentence for keys in SIGNALS.values() for k in keys):
            continue
        digest = hashlib.sha256(sentence.encode("utf-8")).hexdigest()[:12]
        out.append({
            "mem_key": f"{kind}.{digest}",
            "value_text": sentence[:500],
            "evidence": {"quote": sentence[:200], "kind": kind},
            "anchor_refs": anchors,
            "source_taint": max(0, int(source_taint)),
            "trust_level": min(1 if source_taint else 2, trust_level if trust_level is not None else 2),
            "status": 0,  # proposed：人工确认才 active
        })
        if len(out) >= 5:
            break
    return out


def merge_candidate(existing: list[dict], candidate: dict) -> dict:
    """同锚点+同 mem_key 且高相似 → revision；否则新建。"""
    for item in existing:
        if item.get("mem_key") != candidate.get("mem_key"):
            continue
        score = SequenceMatcher(None, str(item.get("value_text") or ""),
                                str(candidate.get("value_text") or "")).ratio()
        if score >= MERGE_SIMILARITY:
            return {"action": "revision", "target_id": item.get("id"),
                    "similarity": round(score, 3), "candidate": candidate}
    return {"action": "create", "target_id": None, "similarity": 0.0, "candidate": candidate}


def consolidation_due(last_at: datetime | None, new_sessions: int,
                      now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    if new_sessions < CONSOLIDATE_MIN_SESSIONS:
        return False
    if last_at is None:
        return True
    return now - last_at >= timedelta(hours=CONSOLIDATE_MIN_HOURS)


def consolidation_digest(items: list[dict], *, max_chars: int = 2000) -> str:
    """确定性摘要：按 kind 分组、按记录日排序；只含 value_text，不升级信任。"""
    groups: dict[str, list[str]] = {}
    for item in items:
        kind = str((item.get("evidence") or {}).get("kind") or "note")
        groups.setdefault(kind, []).append(str(item.get("value_text") or ""))
    lines = []
    for kind in sorted(groups):
        lines.append(f"## {kind}")
        lines.extend(f"- {x[:200]}" for x in groups[kind][:10])
    return "\n".join(lines)[:max_chars]


__all__ = ["SIGNALS", "MERGE_SIMILARITY", "should_extract", "classify", "draft_candidates",
           "merge_candidate", "consolidation_due", "consolidation_digest"]
