"""C-R02 纪要单测：FunASR 说话人分段提取 / [说话人N] 渲染 / 行动项 quote 证据闭合 / due 归一。"""
from __future__ import annotations

from modules.crm.voice_notes import (
    _norm_note,
    _render_diarized,
    _speakers_of,
    _verify_action_items,
)


def test_speakers_of_funasr_segments_with_speaker():
    """FunASR runtime 完整形态（segments 带 speaker）→ 说话人分段。"""
    data = {"text": "你好", "segments": [
        {"text": "请把图纸发我们。", "speaker": "0", "start": 0.0, "end": 2.0},
        {"text": "好的，周三前发。", "speaker": "1", "start": 2.1, "end": 4.0}]}
    segs = _speakers_of(data)
    assert segs and len(segs) == 2 and segs[0]["speaker"] == "0"


def test_speakers_of_plain_openai_shape_is_none():
    """OpenAI 兼容形态（纯 text / segments 无 speaker）→ None（diarization 显式不可用）。"""
    assert _speakers_of({"text": "今天聊了项目"}) is None
    assert _speakers_of({"segments": [{"text": "无说话人字段"}]}) is None
    assert _speakers_of({}) is None


def test_render_diarized_merges_consecutive_same_speaker():
    segs = [{"text": "第一句。", "speaker": "0"}, {"text": "第二句。", "speaker": "0"},
            {"text": "回复内容。", "speaker": "1"}]
    out = _render_diarized(segs)
    assert "[说话人0] 第一句。第二句。" in out and "[说话人1] 回复内容。" in out


def test_action_items_quote_evidence_closed():
    """quote 在转写稿逐字出现才保留；编造 quote 丢弃并计数（防编造红线）。"""
    transcript = "施工单位要求我方在本月25日前提供幕墙预埋件图。"
    items = [
        {"content": "提供预埋件图", "owner": None, "due": None, "quote": "在本月25日前提供幕墙预埋件图"},
        {"content": "编造的行动", "owner": None, "due": None, "quote": "转写稿里没有这句话"},
        {"content": "无quote保留", "owner": None, "due": None, "quote": None},
    ]
    kept, dropped = _verify_action_items(items, transcript)
    assert dropped == 1 and len(kept) == 2
    assert kept[0]["quote"] in transcript


def test_norm_note_action_items_due_iso_only_and_cap_8():
    """due 仅接受 ISO8601（无法归一如实 null——不猜测）；行动项上限 8（〔MM30〕同族口径）。"""
    note = _norm_note({"action_items": [
        {"content": "a", "due": "2026-12-25"}, {"content": "b", "due": "本月25日前"},
        {"content": "c", "due": "not-a-date"}] + [{"content": f"x{i}"} for i in range(10)]}, "t")
    assert note["action_items"][0]["due"] == "2026-12-25"
    assert note["action_items"][1]["due"] is None and note["action_items"][2]["due"] is None
    assert len(note["action_items"]) == 8


def test_norm_note_legacy_task_title_becomes_action_item():
    """旧 task_title（I6 单任务字段）在归一层保留——worker 层兼容旧输出（归一不动它，提案层归并）。"""
    note = _norm_note({"task_title": "发送报价单", "task_deadline": "2026-12-01"}, "t")
    assert note["task_title"] == "发送报价单" and note["action_items"] == []
