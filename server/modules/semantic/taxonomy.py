"""业务分类体系（AI_INSIGHT_GOVERNANCE_DESIGN §4.4）。

边界：多标签加权打分；只用于标签/排序/覆盖度分析，不用于权限。
配置来自 `ai/config/taxonomy.yaml`；版本随结果返回，便于追溯分类漂移。
"""
from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

import yaml

_CONFIG = Path(__file__).resolve().parent.parent.parent / "ai" / "config" / "taxonomy.yaml"
_WORD = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{2,}")
_CN = re.compile(r"[\u4e00-\u9fff]{2,6}")
_STOP = {"我们", "他们", "以及", "一个", "可以", "进行", "相关", "通过", "项目", "公告", "内容", "服务"}


@lru_cache(maxsize=1)
def load_taxonomy() -> dict:
    try:
        data = yaml.safe_load(_CONFIG.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        data = {}
    data.setdefault("version", "default")
    data.setdefault("threshold", 1.0)
    data.setdefault("nodes", [])
    return data


def _match(keyword: str, text: str) -> int:
    kw = str(keyword or "").strip().lower()
    if not kw:
        return 0
    if re.match(r"^[a-z0-9][a-z0-9 _-]*$", kw, re.IGNORECASE):
        return len(re.findall(r"\b" + re.escape(kw) + r"\b", text, re.IGNORECASE))
    return text.count(kw)


def classify_text(text: str) -> dict:
    """返回 {labels:[{id,name,score}], version, unclassified}。"""
    normalized = str(text or "").lower()
    cfg = load_taxonomy()
    threshold = float(cfg.get("threshold") or 1.0)
    scored: list[dict] = []
    for node in cfg.get("nodes") or []:
        score = 0.0
        for keyword in node.get("keywords") or []:
            score += _match(keyword, normalized) * float(node.get("weight") or 1.0)
        if score >= threshold:
            scored.append({"id": str(node.get("id") or ""), "name": str(node.get("name") or ""),
                           "score": round(score, 3)})
    scored.sort(key=lambda x: (-x["score"], x["id"]))
    return {"labels": scored, "version": str(cfg.get("version") or "default"),
            "unclassified": not scored}


def _known_keywords() -> set[str]:
    out: set[str] = set()
    for node in load_taxonomy().get("nodes") or []:
        for kw in node.get("keywords") or []:
            out.add(str(kw).lower())
    return out


def _candidate_terms(text: str) -> list[str]:
    lower = str(text or "").lower()
    terms = [w.lower() for w in _WORD.findall(lower)]
    terms += [w for w in _CN.findall(str(text or "")) if w not in _STOP]
    return [t for t in terms if len(t) >= 2 and t not in _STOP]


def coverage(texts: list[str], limit: int = 10) -> dict:
    """分类覆盖率 + 未分类高频词（供管理员评估新标签，不自动改 taxonomy）。"""
    classified = 0
    uncovered = Counter()
    known = _known_keywords()
    for text in texts:
        result = classify_text(text)
        if result["labels"]:
            classified += 1
            continue
        for term in _candidate_terms(text):
            if term not in known:
                uncovered[term] += 1
    total = len(texts)
    return {
        "version": str(load_taxonomy().get("version") or "default"),
        "total": total,
        "classified": classified,
        "unclassified": total - classified,
        "coverage": round(classified / total, 4) if total else 1.0,
        "suggested_terms": [{"term": term, "count": count} for term, count in uncovered.most_common(limit)],
    }


__all__ = ["classify_text", "coverage", "load_taxonomy"]
