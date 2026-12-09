"""自治评审引擎（W2.4）：读取晋级目标 + 滚动指标 → 产出**建议**（不自动改配置）。

与 `ai/autonomy.py` 的关系：复用 `RollingMetrics` / `Thresholds` / `decide`；本模块只做
“目标登记（YAML）+ 批量建议”，真正的晋级仍走平台/Git 配置 + 人工审批（overlay 只降级）。

指标来自 DB（agent_runs / ai_plan / ai_observed_action）的滚动统计；为可离线单测，本模块
接受已计算好的 `RollingMetrics` 映射（DB 查询由 scheduler/脚本注入）。
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel

from ai.autonomy import AutonomyLevel, RollingMetrics, Thresholds, decide

_CONFIG = Path(__file__).resolve().parent / "config" / "autonomy_ladder.yaml"
_CONTRACT_VERSION = 1


class AutonomyTarget(BaseModel):
    agent_id: str
    skill_id: str
    level: AutonomyLevel
    thresholds: dict | None = None


def load_targets(path: Path | None = None) -> list[AutonomyTarget]:
    data = yaml.safe_load((path or _CONFIG).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("contract_version") != _CONTRACT_VERSION:
        raise ValueError(f"autonomy_ladder.yaml contract_version 必须为 {_CONTRACT_VERSION}")
    out: list[AutonomyTarget] = []
    for t in data.get("targets") or []:
        out.append(AutonomyTarget(**t))  # 非法 level 即抛（fail-closed）
    return out


def recommend(targets: list[AutonomyTarget],
              metrics_by_key: dict[tuple[str, str], RollingMetrics],
              *, default_thresholds: Thresholds | None = None) -> list[dict]:
    """为每个目标给出晋级/回滚建议。只读纯函数，无副作用。"""
    default_thresholds = default_thresholds or Thresholds()
    out: list[dict] = []
    for t in targets:
        m = metrics_by_key.get((t.agent_id, t.skill_id), RollingMetrics())
        thr = Thresholds(**t.thresholds) if t.thresholds else default_thresholds
        decision, reason = decide(t.level, m, thr)
        out.append({
            "agent_id": t.agent_id, "skill_id": t.skill_id, "level": t.level.value,
            "decision": decision.value, "reason": reason,
            "metrics": m.model_dump(),
        })
    return out


__all__ = ["AutonomyTarget", "load_targets", "recommend"]
