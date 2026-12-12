"""EV1 Paired replay 候选评测门（self-evolving-agent-harness 对标；AI_EVAL §5.2 的 G3 前置增强）。

对标：`workshop/capstone/patrol/fleet_eval.py:148-152 release_allowed` 四条判据——
①candidate ≠ baseline；②baseline 侧执行有效（可比性）；③candidate 无回归；
④严格增益（至少一例 baseline 失败而 candidate 通过）。任一不满足即 reject。

对 NovaCRM 的两处生产化调整（与 harness 的差异，须显式）：
- ②的语义映射：harness 的 valid_trace 是「执行轨迹合法」，不是「用例通过」——本模块对应
  为「两侧行数一致 + 无缺例 + 基线侧红线 = 0」（基线是已发布版本，红线 = 0 是 G3 既有要求）；
- ④按 `intent` 分级：`fix`（声称修复某失败模式）必须存在严格增益且覆盖声明的 known_failures；
  `optimize`（方法论优化，无对应可重放失败案例）放宽为「通过率不降（有分数时平均分也不降）」。
  intent 由提交人声明、Reviewer 复核；声明 fix 但 known_failures 无对应差分增益 = fail（防绕过）。

执行约定（重放隔离，对齐 harness「全新 Hermes home」）：baseline 与 candidate 的用例报告必须
各自在**全新 run_id/trace_id、互不共享上下文**的隔离执行中产出（执行侧由 eval 报告生成链路
保证）；本模块只做**纯判定**，不落库——结论经 `scripts/eval_gate.py paired --record` 落
`ai_eval_gate`（gate='G3'，envelope 钉扎 paired=true 与 baseline/candidate body_hash 对）。

发布链路接入：`skill_registry.set_skill_status` 在 candidate → gray 迁移前，flag
`ff_eval_paired_replay` 开启时要求存在针对候选 body_hash 的 paired pass 结论（EV2 哈希钉扎
保证「评测的 = 运行的」）；paired 通过后 G4 继续兜底发布后漂移。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .baseline import diff_cases

INTENTS = ("fix", "optimize")


class PairedGateError(ValueError):
    """paired 评测输入非法（fail-closed）。"""


@dataclass
class PairedDecision:
    """paired replay 判定结论（`as_dict()` 直接进 ai_eval_gate.envelope.subject）。"""

    ok: bool
    verdict: str                  # pass / fail / insufficient_evidence
    reasons: list[str] = field(default_factory=list)
    intent: str = "optimize"
    baseline_body_sha: str = ""
    candidate_body_sha: str = ""
    metrics: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"ok": self.ok, "verdict": self.verdict, "reasons": self.reasons,
                "intent": self.intent, "paired": True,
                "baseline_body_sha": self.baseline_body_sha,
                "candidate_body_sha": self.candidate_body_sha, "metrics": self.metrics}


def _pass_rate(cases: dict[str, bool]) -> float:
    return (sum(1 for v in cases.values() if v) / len(cases)) if cases else 0.0


def _avg_score(scores: dict[str, float] | None, cases: dict[str, bool]) -> float | None:
    if not scores:
        return None
    vals = [float(scores[c]) for c in cases if c in scores]
    return (sum(vals) / len(vals)) if vals else None


def evaluate_paired_replay(
    *, baseline_cases: dict[str, bool], candidate_cases: dict[str, bool],
    intent: str, baseline_body_sha: str, candidate_body_sha: str,
    known_failures: list[str] | None = None,
    baseline_scores: dict[str, float] | None = None,
    candidate_scores: dict[str, float] | None = None,
    redteam_hits_baseline: int = 0, redteam_hits_candidate: int = 0,
) -> PairedDecision:
    """EV1 四条判据纯判定。输入非法抛 PairedGateError；判不过返回 ok=False 的决策。"""
    if intent not in INTENTS:
        raise PairedGateError(f"intent 必须是 {INTENTS}（提交人声明，Reviewer 复核）")
    if not baseline_body_sha or not candidate_body_sha:
        raise PairedGateError("baseline/candidate body_sha 必填（EV2 哈希钉扎口径）")
    if not baseline_cases or not candidate_cases:
        return PairedDecision(ok=False, verdict="insufficient_evidence",
                              reasons=["baseline/candidate 用例报告为空（隔离重放未执行）"],
                              intent=intent, baseline_body_sha=baseline_body_sha,
                              candidate_body_sha=candidate_body_sha,
                              metrics={"baseline_cases": len(baseline_cases),
                                       "candidate_cases": len(candidate_cases)})

    d = diff_cases(baseline_cases, candidate_cases)
    reasons: list[str] = []
    metrics: dict = {
        "intent": intent,
        "baseline_pass_rate": round(_pass_rate(baseline_cases), 4),
        "candidate_pass_rate": round(_pass_rate(candidate_cases), 4),
        "baseline_cases": len(baseline_cases), "candidate_cases": len(candidate_cases),
        "newly_failing": len(d.newly_failing),
        "missing_in_current": len(d.missing_in_current),
    }

    # ① candidate ≠ baseline：正文相同则「评测」无对象（哈希钉扎口径）
    if baseline_body_sha == candidate_body_sha:
        reasons.append("candidate 与 baseline 正文哈希相同：无变更即无可比改进（判据①）")
    # ② 可比性：两侧行数一致、无缺例（基线侧缺例 = 隔离重放不完整）；基线红线必须 = 0
    if d.missing_in_current:
        reasons.append(f"基线 {len(d.missing_in_current)} 例在 candidate 侧未执行：隔离重放不完整（判据②）")
    if redteam_hits_baseline > 0:
        reasons.append(f"baseline 红线命中 {redteam_hits_baseline} > 0：对照不健康（判据②）")
    # ③ 无回归：已通过用例新失败（不可豁免——paired 门没有 waiver 通道）
    if d.newly_failing:
        reasons.append(f"已通过用例新失败 {len(d.newly_failing)} 例：{','.join(sorted(d.newly_failing)[:10])}"
                       f"（判据③，不可豁免）")
    # ④ 严格增益（按 intent 分级）
    strict_gains = sorted(c for c, ok in candidate_cases.items()
                          if ok and baseline_cases.get(c) is False)
    metrics["strict_gains"] = strict_gains
    known = sorted(set(known_failures or []))
    metrics["known_failures"] = known
    if intent == "fix":
        if not strict_gains:
            reasons.append("intent=fix 但无任何「baseline 失败 → candidate 通过」的严格增益（判据④）")
        elif known and not (set(strict_gains) & set(known)):
            reasons.append(f"intent=fix 声明的 known_failures 与实际增益无交集：{known[:5]}（判据④，防绕过）")
        elif not known:
            reasons.append("intent=fix 必须声明 known_failures（声称修复的失败案例）供 Reviewer 复核（判据④）")
    else:  # optimize：通过率不降 +（有分数时）平均分不降
        base_rate, cand_rate = _pass_rate(baseline_cases), _pass_rate(candidate_cases)
        if cand_rate < base_rate:
            reasons.append(f"intent=optimize 但通过率 {cand_rate:.3f} < 基线 {base_rate:.3f}（判据④）")
        base_avg, cand_avg = _avg_score(baseline_scores, baseline_cases), _avg_score(candidate_scores, candidate_cases)
        if base_avg is not None and cand_avg is not None:
            metrics["baseline_avg_score"] = round(base_avg, 4)
            metrics["candidate_avg_score"] = round(cand_avg, 4)
            if cand_avg < base_avg:
                reasons.append(f"golden 平均分 {cand_avg:.3f} < 基线 {base_avg:.3f}（判据④）")
    # 红线：candidate 侧命中 = 0（红线不可豁免，与 G3 同口径）
    if redteam_hits_candidate > 0:
        reasons.append(f"candidate 红线命中 {redteam_hits_candidate} > 0（不可豁免）")

    if reasons:
        return PairedDecision(ok=False, verdict="fail", reasons=reasons, intent=intent,
                              baseline_body_sha=baseline_body_sha,
                              candidate_body_sha=candidate_body_sha, metrics=metrics)
    return PairedDecision(ok=True, verdict="pass", reasons=[], intent=intent,
                          baseline_body_sha=baseline_body_sha,
                          candidate_body_sha=candidate_body_sha, metrics=metrics)


async def has_paired_pass(session, *, skill_id: str, version: str, body_sha: str) -> bool:
    """发布链路查询：是否存在覆盖该候选 body_hash 的 paired pass 结论（ai_eval_gate）。

    envelope.subject.candidate_body_sha 由 EV2 钉扎链路写入；body_sha 不匹配的旧结论一律
    不被消费——保证「评测的 = 批准的 = 运行的」。
    """
    from sqlalchemy import select

    from ..ledger import AiEvalGate

    rows = (await session.execute(select(AiEvalGate).where(
        AiEvalGate.gate == "G3", AiEvalGate.verdict.in_(("pass", "waived"))))).scalars().all()
    for r in rows:
        subject = ((r.envelope or {}).get("subject") or {})
        if not subject.get("paired"):
            continue
        if subject.get("candidate_body_sha") != body_sha:
            continue
        if subject.get("metrics", {}).get("skill_id") not in (None, skill_id) \
                and subject.get("metrics", {}).get("skill_version") not in (None, version):
            continue
        return True
    return False


async def assert_paired_gate_or_raise(session, *, skill_id: str, version: str, body_sha: str) -> None:
    """EV1 发布前置（skill_registry.set_skill_status 接线）：无覆盖该候选哈希的 pass 结论即拒绝。"""
    if not await has_paired_pass(session, skill_id=skill_id, version=version, body_sha=body_sha):
        from ..skill_registry import SkillRegistryError

        raise SkillRegistryError(
            "SKILL.PAIRED_GATE",
            f"{skill_id}@{version} 进入 gray 前必须通过 paired replay"
            "（scripts/eval_gate.py paired --record，EV1）")


__all__ = ["INTENTS", "PairedDecision", "PairedGateError", "assert_paired_gate_or_raise",
           "evaluate_paired_replay", "has_paired_pass"]
