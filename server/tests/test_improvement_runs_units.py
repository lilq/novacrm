"""EV6 改进闭环证据链单测（状态机转移表 / 非法迁移 fail-closed / 时间戳语义）。"""
import pytest

from ai.improvement_runs import ImprovementRunError, check_transition


def test_happy_path_transitions():
    check_transition("proposed", "approved")
    check_transition("approved", "published")
    check_transition("published", "adopted")


def test_rollback_terminal_paths():
    check_transition("proposed", "rejected")
    check_transition("approved", "rejected")
    check_transition("published", "rolled_back")
    check_transition("adopted", "rolled_back")   # 采用后仍可被 G4 回滚


def test_illegal_transitions_rejected():
    for old, new in (("proposed", "published"),      # 未经批准直接发布
                     ("proposed", "adopted"),
                     ("rejected", "approved"),        # 终态不可复活
                     ("rolled_back", "published"),
                     ("adopted", "approved"),
                     ("published", "approved")):
        with pytest.raises(ImprovementRunError) as ei:
            check_transition(old, new)
        assert ei.value.code == "IMPROVEMENT.TRANSITION"


def test_invalid_status_rejected():
    with pytest.raises(ImprovementRunError) as ei:
        check_transition("proposed", "cancelled")
    assert ei.value.code == "IMPROVEMENT.STATUS_INVALID"


def test_same_status_is_noop():
    check_transition("proposed", "proposed")


def test_model_shape():
    from ai.improvement_runs import AiImprovementRun

    row = AiImprovementRun(id=1, tenant_id=0, kind="skill_evolution", trigger="eval_fail",
                           skill_id="bid.draft", status="proposed",
                           source_refs={"eval_gate_ids": [7], "run_ids": [11, 12]})
    assert AiImprovementRun.__tablename__ == "ai_improvement_run"
    assert row.source_refs["eval_gate_ids"] == [7]
    assert row.status == "proposed"
