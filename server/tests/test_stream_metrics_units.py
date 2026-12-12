"""stream_metrics 口径单测（PERF_DESIGN §4.3〔P6〕；P-0 阶段验收）。

口径红线逐条验证：空块/心跳不充当首 Token、空白字符是正文、缺失记 None 不填 0、
字符间隔不得读作 TPOT、token 边界确定性（与 mock-perf provider 同源可复算）。
"""

import pytest

from infra.stream_metrics import (
    StreamStats,
    compute_stream_metrics,
    is_effective_answer,
    judge_from_stats,
    tokenize,
)


# ── tokenize：确定性 token 边界 ──

def test_tokenize_cjk_per_char() -> None:
    assert tokenize("客户线索") == ["客", "户", "线", "索"]


def test_tokenize_latin_runs_and_spaces() -> None:
    assert tokenize("iPhone 15 Pro") == ["iPhone", " ", "15", " ", "Pro"]


def test_tokenize_mixed_cjk_latin() -> None:
    # CJK 单字成 token，Latin 连串成 token，边界不粘连（"U盘" 不得并成一个）
    assert tokenize("跟进U盘客P08号") == ["跟", "进", "U", "盘", "客", "P08", "号"]


def test_tokenize_none_and_empty() -> None:
    assert tokenize(None) == []
    assert tokenize("") == []


def test_tokenize_deterministic_same_input() -> None:
    text = "商机中标金额 1,200.50 元（含税）"
    assert tokenize(text) == tokenize(text)


# ── is_effective_answer：只排除协议层空内容 ──

def test_effective_answer_excludes_only_protocol_empty() -> None:
    assert is_effective_answer(None) is False
    assert is_effective_answer("") is False
    assert is_effective_answer(" ") is True  # 空白字符是答复正文
    assert is_effective_answer("客") is True


# ── compute_stream_metrics ──

def test_ttft_ignores_empty_chunks_and_missing_not_zero() -> None:
    events = [("", 100), (None, 150), ("客", 200), ("户线", 260), ("索", 300)]
    stats = compute_stream_metrics(events)
    assert stats.ttft_ms == 200  # 空块不充当首 Token
    assert stats.empty_chunks == 2
    assert stats.token_count == 4


def test_ttft_none_when_no_timestamps() -> None:
    stats = compute_stream_metrics(["客", "户"])
    assert stats.ttft_ms is None  # 缺失记 None，不填 0
    assert stats.tpot_ms is None


def test_tpot_mean_of_token_arrival_diffs() -> None:
    # token 到达时刻 = 末字符所属片段到达时刻：("客",100)["客"@100], ("户",200)["户"@200], ("索",400)["索"@400]
    stats = compute_stream_metrics([("客", 100), ("户", 200), ("索", 400)])
    # token 时刻 [100, 200, 400] → 差 [100, 200] → TPOT 150
    assert stats.tpot_ms == 150.0


def test_tpot_zero_diff_within_multi_token_segment_is_part_of_single_source() -> None:
    # ("户线", 200) 两个 token 共享片段到达时刻 → 内部差 0（单一口径如此定义）
    stats = compute_stream_metrics([("客", 100), ("户线", 200)])
    assert stats.tpot_ms == 50.0  # 差 [0, 100] → 50
    assert stats.token_count == 3


def test_tpot_none_for_single_token() -> None:
    stats = compute_stream_metrics([("客", 100)])
    assert stats.token_count == 1
    assert stats.tpot_ms is None  # 仅 token 数 > 1 适用


def test_char_intervals_kept_separate_and_capped() -> None:
    events = [("段", i * 10) for i in range(150)]  # 单 CJK 字 = 单 token
    stats = compute_stream_metrics(events)
    assert len(stats.char_interval_ms) == 100  # MAX_INTERVAL_SAMPLES 上限
    assert stats.token_count == 150


def test_whitespace_event_is_effective_and_counts_token() -> None:
    stats = compute_stream_metrics([("客", 100), (" ", 150), ("户", 200)])
    assert stats.token_count == 3
    assert stats.empty_chunks == 0
    assert stats.ttft_ms == 100


def test_mixed_tuple_and_bare_content() -> None:
    stats = compute_stream_metrics(["客", ("户", 200)])
    assert stats.token_count == 2
    assert stats.last_token_at_ms == 200


def test_as_dict_contains_units_and_boundary_source() -> None:
    stats = compute_stream_metrics([("客", 1), ("户", 2)])
    d = stats.as_dict()
    assert d["token_boundary_source"] == "infra/stream_metrics.py::tokenize"
    assert "ms/token" in d["tpot_unit"]
    assert "不得读作 TPOT" in d["char_interval_unit"]


def test_judge_from_stats_flat_fields() -> None:
    stats = compute_stream_metrics([("客", 100), ("户", 200)])
    flat = judge_from_stats(stats)
    assert set(flat.keys()) == {"ttft_ms", "tpot_ms", "token_count", "empty_chunks"}
    assert flat["token_count"] == 2


def test_stream_stats_default_missing_not_filled() -> None:
    s = StreamStats()
    assert s.ttft_ms is None and s.tpot_ms is None  # 缺省 None 不填 0
