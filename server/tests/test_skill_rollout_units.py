"""EV5 请求级分桶灰度 + 守卫状态机单测（分桶性质 / 守卫规则表驱动 / 双闸路由）。"""
from ai.skill_rollout import (
    BPS_MAX,
    bucket_of,
    gray_policy_bps,
    guard_decide,
    resolve_candidate_route,
    rollout_weight,
)

S = "bid.draft"


# ── 分桶函数性质 ──────────────────────────────────────────────────────────

def test_bucket_stable_per_request():
    """同 (tenant, skill, run) 稳定。"""
    assert bucket_of(1, S, 100) == bucket_of(1, S, 100)
    assert rollout_weight(1, S, 100, {"bps": 5000}) == rollout_weight(1, S, 100, {"bps": 5000})


def test_bucket_roughly_uniform():
    """全域近似均匀：10000 个请求在 bps=5000 下的命中率 ≈ 50%（±5%）。"""
    hits = sum(1 for i in range(10000) if rollout_weight(1, S, i, {"bps": 5000}) > 0)
    assert abs(hits - 5000) < 500


def test_bps_zero_full_baseline_and_max_full_candidate():
    assert all(rollout_weight(1, S, i, {"bps": 0}) == 0 for i in range(100))
    assert all(rollout_weight(1, S, i, {"bps": BPS_MAX}) == BPS_MAX for i in range(100))


def test_gray_policy_invalid_falls_back_to_full():
    assert gray_policy_bps(None) == BPS_MAX
    assert gray_policy_bps({}) == BPS_MAX
    assert gray_policy_bps({"bps": "abc"}) == BPS_MAX
    assert gray_policy_bps({"bps": 99999}) == BPS_MAX  # clamp


# ── 守卫状态机（规则表驱动） ──────────────────────────────────────────────

def test_guard_load_failure_stops():
    d = guard_decide(window={"sample_size": 100, "load_ok": False}, baseline=None,
                     current_bps=2500)
    assert d.action == "stopped" and d.new_bps == 0


def test_guard_fail_rate_deviation_stops():
    d = guard_decide(window={"sample_size": 200, "fail_rate": 0.30}, baseline={"fail_rate": 0.10},
                     current_bps=2500)
    assert d.action == "stopped" and d.new_bps == 0 and any("守卫②" in r for r in d.reasons)


def test_guard_distribution_shift_stops():
    d = guard_decide(window={"sample_size": 200, "distribution_shift": 0.4}, baseline=None,
                     current_bps=2500)
    assert d.action == "stopped" and any("守卫③" in r for r in d.reasons)


def test_guard_low_samples_pauses_not_stops():
    """样本不足且无劣化证据 → paused（不动流量，等下个窗口）。"""
    d = guard_decide(window={"sample_size": 10, "fail_rate": 0.1}, baseline={"fail_rate": 0.1},
                     current_bps=2500)
    assert d.action == "paused" and d.new_bps == 2500


def test_guard_deviation_wins_over_low_samples():
    """劣化证据优先于样本守卫：fail_rate 严重偏离基线时即使样本少也停投。"""
    d = guard_decide(window={"sample_size": 10, "fail_rate": 0.9}, baseline={"fail_rate": 0.1},
                     current_bps=2500)
    assert d.action == "stopped" and d.new_bps == 0


def test_guard_missing_metric_keys_do_not_participate():
    """口径未定义的指标省略键不参与判定（g4_collect 同口径），不猜数。"""
    d = guard_decide(window={"sample_size": 200}, baseline={"fail_rate": 0.1},
                     current_bps=2500)
    assert d.action == "ok"


def test_guard_expands_after_consecutive_windows():
    d1 = guard_decide(window={"sample_size": 100}, baseline=None, current_bps=2500,
                      consecutive_ok=0)
    assert d1.action == "ok"
    d2 = guard_decide(window={"sample_size": 100}, baseline=None, current_bps=2500,
                      consecutive_ok=1)
    assert d2.action == "expanded" and d2.new_bps == 5000
    d3 = guard_decide(window={"sample_size": 100}, baseline=None, current_bps=5000,
                      consecutive_ok=1)
    assert d3.action == "expanded" and d3.new_bps == 10000


def test_guard_stops_at_target_weight():
    d = guard_decide(window={"sample_size": 100}, baseline=None, current_bps=10000,
                     consecutive_ok=1)
    assert d.action == "ok" and d.new_bps == 10000


# ── 双闸路由 ──────────────────────────────────────────────────────────────

def test_route_requires_tenant_and_bucket():
    policy = {"bps": 10000}
    assert resolve_candidate_route(tenant_hit=False, policy=policy, tenant_id=1, skill_id=S, run_id=1) is False
    assert resolve_candidate_route(tenant_hit=True, policy=policy, tenant_id=1, skill_id=S, run_id=1) is True


def test_route_bps_zero_blocks_even_whitelisted_tenant():
    assert resolve_candidate_route(tenant_hit=True, policy={"bps": 0},
                                   tenant_id=1, skill_id=S, run_id=1) is False


def test_route_no_policy_keeps_tenant_whitelist_semantics():
    assert resolve_candidate_route(tenant_hit=True, policy=None,
                                   tenant_id=1, skill_id=S, run_id=1) is True
