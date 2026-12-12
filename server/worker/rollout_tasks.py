"""EV5 灰度守卫评估任务（从 worker.main 拆出，W3.4 棘轮口径；batch 队列）。

数据源：`agent_runs` 窗口真实口径（handoff_rate/permission_denied_rate 无稳定口径，
按 g4_collect.py:13 同款「省略键不猜数」处理）。守卫判定纯函数在 `ai/skill_rollout.py`。
"""
from __future__ import annotations

from .broker import batch_broker

ROLLOUT_WINDOW_HOURS = 1   # 评估窗口默认 1 小时（投标季高峰事故半径从「天」缩到「小时」）


async def _rollout_window_metrics(session, *, skill_id: str, candidate_version: str,
                                  window_hours: int) -> dict:
    """灰度窗口指标（agent_runs 真实口径）；候选/基线分开统计。"""
    from sqlalchemy import text as _sql_text

    rows = (await session.execute(_sql_text(
        "SELECT skill_version, status, degraded FROM agent_runs "
        "WHERE skill = :k AND gmt_create_time >= now() - (:h || ' hours')::interval"),
        {"k": skill_id, "h": str(int(window_hours))})).all()
    cand = [r for r in rows if r[0] == candidate_version]
    active = [r for r in rows if r[0] != candidate_version]
    cand_n, active_n = len(cand), len(active)

    def _rates(pool):
        n = len(pool)
        if not n:
            return {}
        fail = sum(1 for r in pool if int(r[1] or 0) in (2, 5))
        degrade = sum(1 for r in pool if bool(r[2]))
        return {"sample_size": n,
                "fail_rate": round(fail / n, 4),
                "degrade_rate": round(degrade / n, 4)}

    out: dict = _rates(cand)
    out["candidate_sample"] = cand_n
    out["baseline"] = _rates(active) or None
    out["load_ok"] = not any(int(r[1] or 0) == 5 for r in cand)  # status=5 隔离中止即装配不健康
    return out


async def _skill_rollout_guard_impl() -> dict:
    """EV5 守卫评估实现：对每个配置了 gray_policy 的 gray skill 跑一个窗口的守卫判定并回写。"""
    from ai.skill_registry import AiSkill, rollback_on_g4
    from ai.skill_rollout import guard_decide
    from infra.audit_chain import audit_write
    from infra.db import tenant_session
    from infra.log import get_logger
    from modules.identity.service import is_flag_on
    from sqlalchemy import select as _select

    log = get_logger("rollout-guard")
    if not await is_flag_on(None, "ff_skill_rollout_bps"):
        return {"ok": True, "skipped": "flag off"}
    async with tenant_session(0) as session:
        gray_rows = (await session.execute(_select(AiSkill).where(
            AiSkill.status == "gray"))).scalars().all()
        evaluated = []
        for row in gray_rows:
            policy = dict(row.gray_policy or {})
            bps = int(policy.get("bps") or 0)
            if bps <= 0 or bps >= 10000:
                continue  # 未参与请求级灰度（0=已停投，10000=未分桶）
            window_hours = int(policy.get("window_hours") or ROLLOUT_WINDOW_HOURS)
            metrics = await _rollout_window_metrics(
                session, skill_id=row.skill_id, candidate_version=row.version,
                window_hours=window_hours)
            baseline = metrics.pop("baseline", None)
            decision = guard_decide(
                window=metrics, baseline=baseline, current_bps=bps, policy=policy,
                consecutive_ok=int(policy.get("consecutive_ok_windows") or 0))
            evaluated.append({"skill_id": row.skill_id, "version": row.version,
                              "decision": decision.as_dict()})
            if decision.action == "stopped":
                # 即时停投 + 触发既有回滚链（隔离 candidate、恢复上一 active 版本）
                policy["bps"], policy["consecutive_ok_windows"] = 0, 0
                row.gray_policy = policy
                await rollback_on_g4(session, row.skill_id,
                                     reason="rollout-guard: " + "; ".join(decision.reasons)[:200])
            elif decision.action == "expanded":
                policy["bps"] = decision.new_bps
                policy["consecutive_ok_windows"] = 0
                row.gray_policy = policy
            elif decision.action == "ok":
                policy["consecutive_ok_windows"] = int(policy.get("consecutive_ok_windows") or 0) + 1
                row.gray_policy = policy
            # paused：维持当前权重，不计入连续达标
            await audit_write(session, 0, category="AI", action="skill.rollout.guard",
                              actor_id=0, actor_name="rollout-guard",
                              target_type="ai_skill", target_id=f"{row.skill_id}@{row.version}",
                              before={"bps": bps}, after={"action": decision.action,
                                                          "bps": policy.get("bps"),
                                                          "metrics": metrics,
                                                          "reasons": decision.reasons})
        await session.commit()
        if evaluated:
            log.info("rollout guard evaluated", count=len(evaluated))
        return {"ok": True, "evaluated": evaluated}


skill_rollout_guard = batch_broker.task(_skill_rollout_guard_impl)

__all__ = ["ROLLOUT_WINDOW_HOURS", "skill_rollout_guard"]
