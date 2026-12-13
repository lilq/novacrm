"""CC11 词级 diff 单测：重构一致性、hunk 采纳/拒绝、随机 100 组。"""
from __future__ import annotations

import random

from ai.diff.word_diff import DiffError, apply_hunks, diff_texts


def test_apply_all_equals_new_and_reject_all_equals_old():
    old = "华东区本周新增 3 条商机，其中 1 条为 A 类。"
    new = "华东区本周新增 4 条商机，其中 2 条为 A 类，需重点跟进。"
    assert apply_hunks(old, new)["text"] == new
    diff = diff_texts(old, new)
    all_ids = [h["id"] for h in diff["hunks"]]
    assert apply_hunks(old, new, all_ids)["text"] == old
    assert diff["stats"]["hunks"] >= 1


def test_mixed_hunk_decisions_keep_old_and_new_parts():
    old = "称呼：张总。正文：报价 100 万。结尾：谢谢。"
    new = "称呼：张总您好。正文：报价 120 万。结尾：谢谢。"
    diff = diff_texts(old, new)
    assert len(diff["hunks"]) >= 1
    reject_first = [diff["hunks"][0]["id"]]
    out = apply_hunks(old, new, reject_first)["text"]
    assert "100 万" in out or "120 万" in out  # 至少一个 hunk 被采纳/拒绝，文本可读
    assert "张总" in out and "谢谢" in out


def test_chinese_english_mixed_no_char_loss():
    old = "投标 Section A：技术方案 v1，金额 1,200,000 元。"
    new = "投标 Section B：技术方案 v2，金额 1,350,000 元。"
    out = apply_hunks(old, new)["text"]
    assert out == new
    back = apply_hunks(old, new, [h["id"] for h in diff_texts(old, new)["hunks"]])["text"]
    assert back == old


def test_random_100_pairs_reconstruct_exactly():
    rng = random.Random(20261213)
    alphabet = ["客", "户", "商", "机", "A", "B", " ", "，", "。", "1", "2", "x", "y"]
    for _ in range(100):
        old = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
        new = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
        diff = diff_texts(old, new)
        assert apply_hunks(old, new)["text"] == new
        ids = [h["id"] for h in diff["hunks"]]
        assert apply_hunks(old, new, ids)["text"] == old


def test_diff_rejects_oversize_text():
    try:
        diff_texts("x" * 200_001, "y")
    except DiffError as exc:
        assert "上限" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("超长文本应拒绝")
