"""I5 Plan 服务单测：overlay 六键只降不升 / 撤销窗口夹取 / GATE-2 observe 窗口数值 / op 16 项权威清单。

全部确定性断言（不依赖 DB/LLM；DB 相关走 E2E）。"""
from __future__ import annotations

import pytest

from ai.plan_service import (
    AUTO_APPLY_OPS,
    AUTONOMY_LEVELS,
    OVERLAY_KEYS,
    PLAN_OPS,
    UNDO_WINDOW_DEFAULT_H,
    PlanError,
    undo_window_hours,
    validate_overlay,
)


def test_plan_ops_authoritative_16():
    """op 权威清单 = AI_DESIGN §3.5 的 16 项（TOOLS §7 记 14 项，不得按较少的一份实现）。"""
    assert len(PLAN_OPS) == 16
    for must in ("lead.establish", "task.recordOutcome", "stage.advance", "config.write",
                 "bid_doc.finalize", "collision.apply", "approval.submit", "mail.draft"):
        assert must in PLAN_OPS, f"缺 op {must}"
    # 命名对齐 PRD：recordOutcome 驼峰（非 record_outcome）
    assert "task.record_outcome" not in PLAN_OPS


def test_auto_apply_whitelist_low_risk_only():
    """G2-4：AUTO_WRITE 白名单只含低风险（建任务/写跟进族）；立项/阶段推进/配置不在内。"""
    assert AUTO_APPLY_OPS <= {"record.create", "comment.create", "task.create", "task.recordOutcome"}
    assert "lead.establish" not in AUTO_APPLY_OPS
    assert "stage.advance" not in AUTO_APPLY_OPS
    assert "config.write" not in AUTO_APPLY_OPS


def test_overlay_six_keys_fail_closed():
    """G2-2：未知键拒绝（fail-closed）；六键白名单。"""
    assert OVERLAY_KEYS == {"disable", "max_effect", "autonomy", "tighten", "context_vars", "locale"}
    with pytest.raises(PlanError):
        validate_overlay({"suggest": True})  # 自造键（词表废止〔ADR-025〕）
    with pytest.raises(PlanError):
        validate_overlay({"max_effect": "SUGGEST"})


def test_overlay_only_downgrade():
    """G2-2：overlay 只降不升——max_effect 向更宽档 / autonomy 向更自治均被拒。"""
    current = {"max_effect": "CONFIRM_WRITE", "autonomy": "observe"}
    assert validate_overlay({"max_effect": "READ"}, current)  # 更严 → 放行
    assert validate_overlay({"autonomy": "L0"}, current)  # 更保守 → 放行
    with pytest.raises(PlanError):
        validate_overlay({"max_effect": "CONFIRM_WRITE", "autonomy": "L1"}, {"max_effect": "READ", "autonomy": "L0"})
    with pytest.raises(PlanError):
        validate_overlay({"autonomy": "L1"}, current)
    # autonomy 词表：L0 < observe < L1（只降不升的基准序）
    assert AUTONOMY_LEVELS.index("L0") < AUTONOMY_LEVELS.index("observe") < AUTONOMY_LEVELS.index("L1")


def test_undo_window_clamp():
    """G2-3：撤销窗口默认 72h，租户可配 24h–7d（越界夹取回落合法区间）。"""
    assert UNDO_WINDOW_DEFAULT_H == 72
    assert undo_window_hours(None) == 72
    assert undo_window_hours(24) == 24
    assert undo_window_hours(24 * 7) == 24 * 7
    assert undo_window_hours(1) == 24  # 低于下限夹取
    assert undo_window_hours(24 * 30) == 24 * 7  # 高于上限夹取
