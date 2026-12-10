"""影子对比落库（阶段 3.2）：把一对 legacy/shadow 结果写成 `ai_runner_shadow_pair` 一行。

判定口径（verdict）：
- `both_failed`：两边都没解析出结构化结果——通常说明技能或提示词本身有问题；
- `better` / `worse`：按「解析成功优先，其次字段数，最后延时」的确定性顺序比较，**不采信模型自评**；
- `equal`：三项都打平。

为什么用确定性规则：G2/G4 的对比报告要能重放；让 judge 参与判定会把「框架切换」变成
「judge 口味变化」（AI_EVAL_DESIGN 也禁止安全/回归类判定交给 judge）。
"""

from __future__ import annotations

import json

from ai.ledger import AiRunnerShadowPair
from ai.runtime import AgentResult
from infra.log import get_logger

log = get_logger("shadow_sink")


def _diff_fields(a: dict | None, b: dict | None) -> dict:
    """只记录键集合与逐键差异（值截断到 200 字符），避免把整段正文写进 JSON 列。"""
    left, right = a or {}, b or {}

    def _short(v):
        s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
        return s[:200]

    keys = sorted(set(left) | set(right))
    out = {
        k: {"legacy": _short(left.get(k)) if k in left else None,
            "shadow": _short(right.get(k)) if k in right else None}
        for k in keys
        if left.get(k) != right.get(k)
    }
    return {"only_in_legacy": sorted(set(left) - set(right)),
            "only_in_shadow": sorted(set(right) - set(left)),
            "changed": out}


def judge_verdict(primary: AgentResult, shadow: AgentResult) -> str:
    if not primary.ok and not shadow.ok:
        return "both_failed"
    if shadow.ok and not primary.ok:
        return "better"
    if primary.ok and not shadow.ok:
        return "worse"
    n_primary, n_shadow = len(primary.data or {}), len(shadow.data or {})
    if n_shadow != n_primary:
        return "better" if n_shadow > n_primary else "worse"
    lp, ls = primary.latency_ms or 0, shadow.latency_ms or 0
    if lp and ls and abs(lp - ls) / max(lp, ls) > 0.2:
        return "better" if ls < lp else "worse"
    return "equal"


def make_shadow_sink(*, skill_id: str, skill_version: str, tenant_id: int, run_id: int | None):
    """构造 `run_skill(shadow_sink=...)` 用的 sink：写一行对比记录，失败只告警不冒泡。"""

    async def _sink(primary: AgentResult, shadow: AgentResult) -> None:
        from infra.db import tenant_session
        from infra.snowflake import new_id

        try:
            async with tenant_session(tenant_id) as session:
                session.add(AiRunnerShadowPair(
                    id=new_id(),
                    tenant_id=tenant_id,
                    run_id=run_id,
                    agent_id=primary.agent_id or shadow.agent_id,
                    skill=skill_id,
                    skill_version=skill_version,
                    parse_ok_legacy=bool(primary.data),
                    parse_ok_shadow=bool(shadow.data),
                    field_diff=_diff_fields(primary.data, shadow.data),
                    latency_ms_legacy=primary.latency_ms,
                    latency_ms_shadow=shadow.latency_ms,
                    verdict=judge_verdict(primary, shadow),
                ))
                await session.commit()
        except Exception as exc:  # noqa: BLE001 —— 对比记录失败不影响业务，但不能静默
            await log.awarning("shadow pair persist failed", agent_id=primary.agent_id, error=str(exc))

    return _sink


__all__ = ["judge_verdict", "make_shadow_sink", "_diff_fields"]
