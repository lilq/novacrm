"""检索消融与融合（W3.2）：从 `service.py` 抽出的纯逻辑，避免主检索文件增长（W3.4 棘轮）。

- `enabled_paths(profile)`：消融 profile → 启用的召回路径集合。
- `recall_delta(base, variant)`：两条结果集差异率（1 − Jaccard），量化某路边际影响。
- `fuse_candidates(...)`：三路召回 → RRF(k=60) 融合 → top-N（与 service 原实现逐行等价）。
"""
from __future__ import annotations

from typing import Any

_RRF_K = 60


def recall_delta(baseline_ids: set[int] | list[int], variant_ids: set[int] | list[int]) -> float:
    """两条结果集的差异率（1 − Jaccard）= 被移除召回路径对结果的边际影响（W3.2 消融）。"""
    b, v = set(baseline_ids), set(variant_ids)
    if not b and not v:
        return 0.0
    union = len(b | v)
    return round(1 - len(b & v) / union, 4) if union else 0.0


def enabled_paths(profile: str | None) -> set[str]:
    """检索消融 profile → 启用的召回路径集合（W3.2）。

    - `full`（默认）：三路全开（关键词 kw + 向量 vec + 元数据 meta）。
    - `no_kw` / `no_vec` / `no_meta`：关掉对应一路（消融度量边际贡献）。
    - `only_kw` / `only_vec` / `only_meta`：只开对应一路。
    未知 profile 回退 full（不静默关路线，避免误配导致检索退化）。
    """
    base = {"kw", "vec", "meta"}
    if not profile or profile == "full":
        return base
    if profile.startswith("only_"):
        name = profile[len("only_"):]
        return {name} if name in base else set(base)
    if profile.startswith("no_"):
        name = profile[len("no_"):]
        return set(base) - {name} if name in base else set(base)
    return set(base)


def fuse_candidates(
    kw_rows: list[Any], vec_rows: list[Any], meta_rows: list[Any], limit: int,
) -> list[dict]:
    """三路召回 RRF 融合（k=60）+ 取 top-N。与原 `service.search` 内联实现逐行等价。"""
    pool: dict[int, dict] = {}
    for path_rows, key in ((kw_rows, "kw"), (vec_rows, "vec"), (meta_rows, "meta")):
        for rank, row in enumerate(path_rows, start=1):
            item = pool.setdefault(row["chunk_id"], {
                "row": dict(row), "kw": 0.0, "vec": 0.0, "meta": 0.0, "cosine": None, "ts": 0.0})
            item[key] += 1.0 / (_RRF_K + rank)
            if key == "vec":
                item["cosine"] = float(row["score"])
            elif key == "kw":
                item["ts"] = max(item["ts"], float(row["score"]))
    for item in pool.values():
        item["rrf"] = item["kw"] + item["vec"] + item["meta"]
    return sorted(pool.values(), key=lambda x: -x["rrf"])[:limit]
