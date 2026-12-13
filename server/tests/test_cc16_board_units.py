"""CC16 任务板纯逻辑单测：可认领判定、退避与事件折叠。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ai.team.board import (MAX_ATTEMPTS, backoff_seconds, can_claim, fold_task_events,
                           trigger_task_key)


def test_can_claim_checks_status_deps_attempts_and_backoff():
    now = datetime.now(timezone.utc)
    assert can_claim({"status": "queued", "attempts": 0}, True, now) is True
    assert can_claim({"status": "claimed", "attempts": 0}, True, now) is False
    assert can_claim({"status": "queued", "attempts": 0}, False, now) is False
    assert can_claim({"status": "queued", "attempts": MAX_ATTEMPTS}, True, now) is False
    future = (now + timedelta(seconds=30)).isoformat()
    assert can_claim({"status": "queued", "attempts": 1,
                      "next_attempt_at": datetime.fromisoformat(future)}, True, now) is False


def test_backoff_is_bounded_exponential():
    assert backoff_seconds(0) == 30
    assert backoff_seconds(1) == 60
    assert backoff_seconds(2) == 120
    assert backoff_seconds(99) == 3600


def test_fold_task_events_matches_summary_states():
    events = [
        {"kind": "created"},
        {"kind": "claimed", "payload": {"attempts": 1}},
        {"kind": "released", "payload": {"reason": "lease_expired"}},
        {"kind": "claimed", "payload": {"attempts": 2}},
        {"kind": "failed", "payload": {"attempts": 2}},
    ]
    view = fold_task_events(events)
    assert view["status"] == "failed" and view["attempts"] == 2
    assert view["event_count"] == 5 and view["last_kind"] == "failed"
    # 人工重试：回到 queued 且次数清零
    retried = fold_task_events(events + [{"kind": "retried", "payload": {}}])
    assert retried["status"] == "queued" and retried["attempts"] == 0
    assert fold_task_events([])["status"] == "unknown"


def test_trigger_task_key_is_idempotent_per_event_and_object():
    card = {"rule_id": "lead.created"}
    a = trigger_task_key("crm.lead.created", {"obj_id": 1}, card)
    b = trigger_task_key("crm.lead.created", {"obj_id": 1}, card)
    c = trigger_task_key("crm.lead.created", {"obj_id": 2}, card)
    assert a == b and a != c
    assert a.startswith("trigger:lead.created:")
