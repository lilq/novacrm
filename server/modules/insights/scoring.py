"""可解释排序（AI_INSIGHT_GOVERNANCE_DESIGN §4.3）。

边界：本模块只做确定性评分，不 import `ai/`、不调用模型。LLM 只解释分数，不产生分数。
权重来自 `ai/config/ranking.yaml`；每个结果带 components / reasons / version，便于人工覆盖与评测。
"""
from __future__ import annotations

import math
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import yaml

_CONFIG = Path(__file__).resolve().parent.parent.parent / "ai" / "config" / "ranking.yaml"
_DEFAULT_WEIGHTS = {
    "brief": {"urgency": 0.30, "value": 0.25, "stage_fit": 0.20, "relationship": 0.15, "novelty": 0.10},
    "collection_review": {"source_trust": 0.30, "completeness": 0.25, "business_relevance": 0.20,
                          "timeliness": 0.15, "novelty": 0.10},
    "kb_review": {"source_trust": 0.25, "freshness": 0.20, "coverage_gap": 0.20,
                  "conflict_risk": 0.20, "usage_demand": 0.15},
    "contact_influence": {"interaction": 0.35, "decision_role": 0.25,
                          "opportunity_involvement": 0.20, "recency": 0.10, "seniority": 0.10},
}


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def log_norm(value: float, ceiling: float) -> float:
    """金额/计数的对数归一（0..1）；ceiling 为业务上限，避免单笔超大金额压扁其余项。"""
    if value is None or value <= 0:
        return 0.0
    return clamp(math.log1p(float(value)) / math.log1p(max(float(ceiling), 1.0)))


def recency_decay(days: float | None, half_life_days: float) -> float:
    """指数衰减：0 天=1，half_life 天=0.5；None 视为很久未触达（0）。"""
    if days is None:
        return 0.0
    return clamp(0.5 ** (max(0.0, float(days)) / max(float(half_life_days), 1.0)))


def novelty_score(days_since_created: float | None, novelty_days: float) -> float:
    """新颖度：novelty_days 内=1；之后线性衰减，3 倍窗口后=0。"""
    if days_since_created is None:
        return 0.0
    d = max(0.0, float(days_since_created))
    window = max(float(novelty_days), 1.0)
    if d <= window:
        return 1.0
    return clamp(1.0 - (d - window) / (window * 3.0))


@lru_cache(maxsize=1)
def load_ranking_config() -> dict:
    try:
        data = yaml.safe_load(_CONFIG.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        data = {}
    data.setdefault("version", "default")
    data.setdefault("scenes", {})
    for scene, weights in _DEFAULT_WEIGHTS.items():
        data["scenes"].setdefault(scene, {"weights": weights, "half_life_days": 14, "novelty_days": 30})
    return data


def scene_config(scene: str) -> dict:
    cfg = load_ranking_config()["scenes"].get(scene)
    if not cfg:
        raise KeyError(f"未知排序场景：{scene}")
    return cfg


def combine(scene: str, components: dict[str, float], reasons: list[str] | None = None) -> dict:
    """按场景权重合成 0..1 分数；缺失分项按 0 处理（不伪造）。"""
    cfg = scene_config(scene)
    weights: dict[str, float] = cfg["weights"]
    total = sum(float(w) for w in weights.values()) or 1.0
    normalized = {k: clamp(components.get(k, 0.0)) for k in weights}
    score = sum(float(weights[k]) * normalized[k] for k in weights) / total
    return {
        "score": round(clamp(score), 4),
        "components": {k: round(v, 4) for k, v in normalized.items()},
        "reasons": list(reasons or []),
        "version": str(cfg.get("version") or load_ranking_config().get("version") or "default"),
    }


def _days_between(now: datetime, then: datetime | None) -> float | None:
    if then is None:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    return max(0.0, (now - then).total_seconds() / 86400.0)


def score_brief_item(item: dict, now: datetime | None = None) -> dict:
    """每日简报条目评分。优先使用调用方显式提供的 `_features`，否则从常见字段推导。"""
    now = now or datetime.now(UTC)
    f = dict(item.get("_features") or {})
    cfg = scene_config("brief")
    half_life = float(cfg.get("half_life_days") or 14)
    novelty_days = float(cfg.get("novelty_days") or 30)

    if "urgency" not in f:
        days_overdue = f.get("days_overdue")
        days_to_deadline = f.get("days_to_deadline")
        if days_overdue is not None:
            f["urgency"] = clamp(float(days_overdue) / 7.0)
        elif days_to_deadline is not None and float(days_to_deadline) <= 7:
            f["urgency"] = clamp(1.0 - float(days_to_deadline) / 7.0)
        else:
            f["urgency"] = 0.3
    if "value" not in f:
        f["value"] = log_norm(f.get("amount") or 0, 10_000_000)
    if "stage_fit" not in f:
        win_rate = f.get("win_rate")
        f["stage_fit"] = clamp(float(win_rate) / 100.0) if win_rate is not None else 0.5
    if "relationship" not in f:
        f["relationship"] = recency_decay(f.get("days_since_touch"), half_life)
    if "novelty" not in f:
        f["novelty"] = novelty_score(f.get("days_since_created"), novelty_days)

    reasons = list(item.get("_score_reasons") or [])
    for key, label in (("urgency", "紧急"), ("value", "高价值"), ("stage_fit", "阶段匹配"),
                       ("relationship", "关系紧密"), ("novelty", "新对象")):
        if f.get(key, 0) >= 0.75 and label not in reasons:
            reasons.append(label)
    return combine("brief", f, reasons)


def score_collection_item(features: dict) -> dict:
    return combine("collection_review", features)


def score_kb_item(features: dict) -> dict:
    return combine("kb_review", features)


def score_contact_influence(features: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    cfg = scene_config("contact_influence")
    f = dict(features)
    f.setdefault("recency", recency_decay(f.get("days_since_touch"), float(cfg.get("half_life_days") or 30)))
    return combine("contact_influence", f)


def apply_brief_scores(items: list[dict], now: datetime | None = None, *,
                       sort: bool = True) -> list[dict]:
    """给简报条目追加 score/score_components/score_reasons/score_version，并按分数排序。

    sort=False 用于 shadow：只附加分数、不改变既有顺序，便于对比旧排序。
    """
    out: list[dict] = []
    for item in items:
        scored = score_brief_item(item, now=now)
        enriched = dict(item)
        enriched["score"] = scored["score"]
        enriched["score_components"] = scored["components"]
        enriched["score_reasons"] = scored["reasons"]
        enriched["score_version"] = scored["version"]
        enriched.pop("_features", None)
        enriched.pop("_score_reasons", None)
        out.append(enriched)
    if sort:
        out.sort(key=lambda x: (-float(x.get("score") or 0), str(x.get("type") or "")))
    return out


__all__ = ["apply_brief_scores", "clamp", "combine", "load_ranking_config", "log_norm",
           "novelty_score", "recency_decay", "scene_config", "score_brief_item",
           "score_collection_item", "score_contact_influence", "score_kb_item"]
