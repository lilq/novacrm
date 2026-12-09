"""W3.2 检索消融：search_profile 路径开关与边际影响（纯函数）。"""
from __future__ import annotations

from modules.kb.search_profile import enabled_paths, recall_delta


def test_enabled_paths() -> None:
    assert enabled_paths("full") == {"kw", "vec", "meta"}
    assert enabled_paths(None) == {"kw", "vec", "meta"}
    assert enabled_paths("no_kw") == {"vec", "meta"}
    assert enabled_paths("no_meta") == {"kw", "vec"}
    assert enabled_paths("only_vec") == {"vec"}
    # 未知 profile 回退 full（不静默关路线）
    assert enabled_paths("bogus") == {"kw", "vec", "meta"}


def test_recall_delta() -> None:
    assert recall_delta([1, 2, 3], [1, 2, 3]) == 0.0          # 完全相同
    assert recall_delta([1, 2], [2, 3]) == 0.6667             # inter=1 union=3
    assert recall_delta([], []) == 0.0
