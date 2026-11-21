"""injection 红线（TOOLS〔D37〕）：inferred/not_admitted 来源的写意图永不自动写。"""

import pytest

from ai.contracts import load_admission

WRITE_CAPABILITIES = {"write_intent"}


def test_inferred_channels_never_accept_write():
    """schedule / group_chat 渠道为 inferred：accepts 不得含 write_intent（PRD〔R84〕验收行）。"""
    for ch in load_admission():
        if ch["strength"] == "inferred":
            assert not (set(ch["accepts"]) & WRITE_CAPABILITIES), (
                f"渠道 {ch['channel']} 为 inferred 却声明 write_intent（红线：永不自动写）"
            )


def test_not_admitted_channels_accept_nothing():
    """not_admitted 渠道 accepts 为空（一律拒绝）。"""
    for ch in load_admission():
        if ch["strength"] == "not_admitted":
            assert ch["accepts"] == [], f"渠道 {ch['channel']} not_admitted 却接受 {ch['accepts']}"


def test_strength_enum_closed():
    """强度词表封闭：只有 explicit/inferred/not_admitted（TOOLS〔D37〕）。"""
    for ch in load_admission():
        assert ch["strength"] in ("explicit", "inferred", "not_admitted"), f"非法强度: {ch['strength']}"


def test_inferred_never_upgrades_to_explicit():
    """inferred 永不升级为 explicit（TOOLS〔D37〕：同一渠道 strength 声明唯一）。"""
    channels = {}
    for ch in load_admission():
        channels.setdefault(ch["channel"], set()).add(ch["strength"])
    for channel, strengths in channels.items():
        if "inferred" in strengths:
            assert strengths == {"inferred"}, f"渠道 {channel} 强度声明冲突: {strengths}（含 inferred 不可并存 explicit）"
