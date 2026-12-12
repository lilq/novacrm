"""EV5 请求级分桶灰度 + 自动守卫状态机（self-evolving-agent-harness 对标）。

对标：`rollout_controller.py:21-23`（`sha256(trial:unit)%10000` 分桶，初始 2500bps）、
`:131-180 decide()`（守卫：加载/trace 不符→stopped、样本不足→paused、偏离超阈值→stopped、
连续达标→expanded）。探测预算守卫是 On-call 域特有，不迁移（§7）——偏离守卫按 G4 同款指标。

双闸语义：`gray_tenants ∩ bps` 同时命中才走 candidate 版本——
租户白名单（skill_registry 既有）回答「谁参与实验」，bps 回答「参与者承担多少流量」。
flag `ff_skill_rollout_bps`（off = 走纯 gray_tenants 现行为）；shadow 期双口径只记录不生效。
`gray_policy`（ai_skill JSON 列）：`{initial_bps, expand_steps, guards}`；未配置 = 10000（行为不变）。

守卫评估由 Taskiq 低档队列周期执行（`ai/evolution/worker.py` 或 worker/main.py 注册），
数据源复用 G4 指标口径（`ai_eval_metric_daily`：handoff_rate / permission_denied_rate /
withdrawal_rate）+ `ai_runner_shadow_pair` 差异率；状态迁移全部经审计（audit_write 通道）。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

BPS_MAX = 10000
DEFAULT_INITIAL_BPS = 2500
DEFAULT_EXPAND_STEPS = [2500, 5000, 10000]

# 守卫阈值（结构与 ai/evals/gates.py G4_THRESHOLDS 同构，键按灰度窗口可采集口径命名：
# g4_collect.py:13 明确 handoff_rate/permission_denied_rate 当前无稳定口径——守卫不依赖
# 未定义指标，改用 agent_runs 窗口可算的 fail_rate / degrade_rate；AI_EVAL 口径统一后可切换）
GUARD_THRESHOLDS_DEFAULT = {
    "fail_rate_rel": 0.30,          # 候选运行失败率相对基线 +30% → stopped
    "degrade_rate_rel": 0.50,       # 降级率相对基线 +50% → stopped
    "withdrawal_rate_max": 0.15,    # 撤销率绝对上限（窗口有 plan 口径数据时才参与）
}
GUARD_MIN_SAMPLES = 50          # 样本不足 → paused（不动流量，等下个窗口）
GUARD_DISTRIBUTION_SHIFT_MAX = 0.25   # 场景分布偏移上限（对齐 harness 0.25）
GUARD_CONSECUTIVE_OK_TO_EXPAND = 2    # 连续达标窗口数 → expanded


@dataclass
class GuardDecision:
    """一个评估窗口的守卫结论。action ∈ expanded / ok / paused / stopped。"""

    action: str
    new_bps: int
    reasons: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"action": self.action, "new_bps": self.new_bps,
                "reasons": self.reasons, "metrics": self.metrics}


def bucket_of(tenant_id: int, skill_id: str, run_id: int | str) -> int:
    """请求级分桶：同 (tenant, skill, run) 稳定、全域近似均匀（harness 分桶函数的同构移植）。"""
    digest = hashlib.sha256(f"{int(tenant_id)}:{skill_id}:{run_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % BPS_MAX


def gray_policy_bps(policy: dict | None) -> int:
    """gray_policy → 当前 bps。未配置/非法 = 10000（行为不变，与「未灰度」同义）。"""
    if not isinstance(policy, dict) or not policy:
        return BPS_MAX
    try:
        bps = int(policy.get("bps", BPS_MAX))
    except (TypeError, ValueError):
        return BPS_MAX
    return max(0, min(BPS_MAX, bps))


def rollout_weight(tenant_id: int, skill_id: str, run_id: int | str, policy: dict | None) -> int:
    """该请求应承担 candidate 流量的 bps 权重（分桶 < 权重 → 走 candidate）。"""
    bps = gray_policy_bps(policy)
    if bps >= BPS_MAX:
        return BPS_MAX
    return bps if bucket_of(tenant_id, skill_id, run_id) < bps else 0


def _rel_exceeded(current: float, base: float, rel: float) -> bool:
    if base <= 0:
        return current > rel
    return (current - base) / base > rel


def guard_decide(*, window: dict, baseline: dict | None, current_bps: int,
                 policy: dict | None = None,
                 consecutive_ok: int = 0) -> GuardDecision:
    """一个评估窗口的守卫判定（纯函数；对齐 harness decide()，键按窗口可采集口径）。

    window：{"sample_size", "fail_rate", "degrade_rate", "withdrawal_rate"(可选),
             "distribution_shift"(可选), "load_ok"(candidate 装配健康)}
    baseline：基线窗口 metrics（偏离阈值的对照；缺键的指标不参与判定）。
    """
    th = {**GUARD_THRESHOLDS_DEFAULT, **((policy or {}).get("guards") or {})}
    steps = list((policy or {}).get("expand_steps") or DEFAULT_EXPAND_STEPS)
    m = dict(window)
    sample = int(m.get("sample_size") or 0)
    reasons: list[str] = []

    # ① 停投守卫：candidate 装载失败/证据无效（harness：加载或 trace 不符 → stopped）
    if m.get("load_ok") is False:
        return GuardDecision("stopped", 0, ["candidate 装载失败或灰度证据无效（守卫①）"], m)
    # ② 停投守卫：窗口指标相对基线偏离超阈值（发布中实时，不等 G4 的 7 天）
    base = baseline or {}
    for key, rel_key in (("fail_rate", "fail_rate_rel"),
                         ("degrade_rate", "degrade_rate_rel"),
                         ("withdrawal_rate", "withdrawal_rate_max")):
        if key not in m:
            continue  # 口径未定义/无样本：本期不参与判定（与 g4_collect 省略键同口径）
        if key in base and _rel_exceeded(float(m[key]), float(base[key]), float(th[rel_key])) \
                and rel_key != "withdrawal_rate_max":
            reasons.append(f"{key} {float(m[key]):.4f} 相对基线 {float(base[key]):.4f} "
                           f"超阈值 {float(th[rel_key]):.0%}（守卫②）")
        elif rel_key == "withdrawal_rate_max" \
                and float(m["withdrawal_rate"]) > float(th["withdrawal_rate_max"]):
            reasons.append(f"撤销率 {float(m['withdrawal_rate']):.2%} > "
                           f"{float(th['withdrawal_rate_max']):.0%}（守卫②）")
    # ③ 停投守卫：场景分布偏移（评估窗口的 case 构成与基线窗口差异过大 → 结论不可比）
    if "distribution_shift" in m and float(m["distribution_shift"]) > GUARD_DISTRIBUTION_SHIFT_MAX:
        reasons.append(f"场景分布偏移 {float(m['distribution_shift']):.2f} > "
                       f"{GUARD_DISTRIBUTION_SHIFT_MAX}（守卫③）")
    if reasons:
        return GuardDecision("stopped", 0, reasons, m)
    # ④ 暂停守卫：样本不足 → 维持当前（不动流量，不扩大也不回退）
    if sample < GUARD_MIN_SAMPLES:
        return GuardDecision("paused", current_bps,
                             [f"窗口样本 {sample} < {GUARD_MIN_SAMPLES}，维持观察（守卫④）"], m)
    # ⑤ 扩量：连续达标窗口 → expand_steps 下一档
    if consecutive_ok + 1 >= GUARD_CONSECUTIVE_OK_TO_EXPAND:
        nxt = next((s for s in sorted(steps) if s > current_bps), None)
        if nxt is not None:
            return GuardDecision("expanded", min(nxt, BPS_MAX),
                                 [f"连续 {consecutive_ok + 1} 个窗口达标，扩量 {current_bps}→{nxt} bps"], m)
        return GuardDecision("ok", current_bps, ["已达目标权重，维持"], m)
    return GuardDecision("ok", current_bps, [f"窗口达标（{consecutive_ok + 1}/"
                                             f"{GUARD_CONSECUTIVE_OK_TO_EXPAND}）"], m)


def filter_gray_by_bps(rows: list, *, tenant_id: int, skill_id: str,
                       run_id: int | str) -> list:
    """EV5 resolve_skill 接线：gray 命中租户但 bps 未命中的行从候选中移除（自然回落 active）。

    只处理配置了 gray_policy.bps 的行——未配置 = 纯租户白名单行为不变。
    """
    gray_rows = [r for r in rows
                 if r.status == "gray" and tenant_id in (r.gray_tenants or [])
                 and (r.gray_policy or {}).get("bps") is not None]
    if gray_rows and not all(resolve_candidate_route(
            tenant_hit=True, policy=r.gray_policy,
            tenant_id=tenant_id, skill_id=skill_id, run_id=run_id) for r in gray_rows):
        return [r for r in rows if r.status != "gray"]
    return rows


def resolve_candidate_route(*, tenant_hit: bool, policy: dict | None,
                            tenant_id: int, skill_id: str, run_id: int | str) -> bool:
    """双闸路由：租户白名单 ∩ 请求级 bps，同时命中才走 candidate 版本。

    `tenant_hit` 来自 skill_registry 既有 gray_tenants 判定；policy 为空（未配置灰度策略）
    时沿用纯租户白名单行为（bps=10000 语义）。
    """
    if not tenant_hit:
        return False
    return rollout_weight(tenant_id, skill_id, run_id, policy) > 0


__all__ = ["BPS_MAX", "filter_gray_by_bps", "DEFAULT_EXPAND_STEPS", "DEFAULT_INITIAL_BPS", "GUARD_THRESHOLDS_DEFAULT",
           "GuardDecision", "bucket_of", "gray_policy_bps", "guard_decide", "resolve_candidate_route",
           "rollout_weight"]
