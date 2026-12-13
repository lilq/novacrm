"""采集分层预筛（AI_INSIGHT_GOVERNANCE_DESIGN §4.4）。

边界：只决定排队/优先级/是否进入 LLM；不决定权限、不决定业务写入。
规则来自 `ai/config/prefilter.yaml`；配置缺失时一律 review（不静默 drop）。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml

_CONFIG = Path(__file__).resolve().parent.parent.parent / "ai" / "config" / "prefilter.yaml"
_ASCII_TOKEN = re.compile(r"^[a-z0-9][a-z0-9 _-]*$", re.IGNORECASE)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def _match(keyword: str, text: str) -> bool:
    kw = str(keyword or "").strip().lower()
    if not kw:
        return False
    if _ASCII_TOKEN.match(kw):
        return bool(re.search(r"\b" + re.escape(kw) + r"\b", text, re.IGNORECASE))
    return kw in text


@lru_cache(maxsize=1)
def load_prefilter_config() -> dict:
    try:
        data = yaml.safe_load(_CONFIG.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        data = {}
    data.setdefault("version", "default")
    data.setdefault("default_action", "review")
    data.setdefault("rules", [])
    return data


def classify_text(text: str) -> dict:
    """返回 {action, rule_id, strong_hits, weak_hits, negative_hits, reason}。"""
    normalized = _normalize(text)
    cfg = load_prefilter_config()
    best: dict | None = None
    for rule in cfg.get("rules") or []:
        strong = [k for k in rule.get("strong") or [] if _match(k, normalized)]
        weak = [k for k in rule.get("weak") or [] if _match(k, normalized)]
        negative = [k for k in rule.get("negative") or [] if _match(k, normalized)]
        min_strong = int(rule.get("min_strong") or 1)
        min_total = int(rule.get("min_total") or 2)
        total = len(strong) + len(weak)
        if strong and len(strong) >= min_strong and total >= min_total:
            action = rule.get("action") or "pass"
        elif negative and not strong:
            action = "drop"
        elif strong or weak:
            action = "review"
        else:
            continue
        candidate = {
            "action": action,
            "rule_id": rule.get("id") or "unnamed",
            "strong_hits": strong,
            "weak_hits": weak,
            "negative_hits": negative,
            "reason": f"{rule.get('id')}: strong={len(strong)} weak={len(weak)} negative={len(negative)}",
        }
        rank = {"drop": 0, "review": 1, "pass": 2}
        if best is None or rank[action] > rank[best["action"]]:
            best = candidate
    if best is not None:
        best["version"] = str(cfg.get("version") or "default")
        return best
    return {"action": str(cfg.get("default_action") or "review"), "rule_id": None,
            "strong_hits": [], "weak_hits": [], "negative_hits": [],
            "reason": "no_rule_matched", "version": str(cfg.get("version") or "default")}


def prefilter_item(title: str, content: str | None = None) -> dict:
    return classify_text(f"{title or ''} {content or ''}")


def should_drop(result: dict) -> bool:
    return result.get("action") == "drop"


def should_review(result: dict) -> bool:
    return result.get("action") in ("review", "drop")


__all__ = ["classify_text", "load_prefilter_config", "prefilter_item", "should_drop", "should_review"]
