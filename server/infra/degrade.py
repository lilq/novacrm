"""降级统一打点（W0.4）。

业务/AI 降级：进程内计数（`nova_degraded_total`）+ 结构化日志。

口径：
- **只记录业务/AI 降级**（模型不可用、记账失败、KB 规划/补检失败、skill 同步跳过等）；
  **观测采集失败**（如 `db.py` 连接池指标兜底）不得调用本函数，避免污染降级指标。
- worker/scheduler 进程内的计数**不进** API `/metrics`（抓取只覆盖 API 进程）；
  worker 侧降级的跨进程可见性需经 OTLP→Alloy 导出，属 W0.4 后续项——本模块先统一口径与计数。
"""

from __future__ import annotations

from enum import Enum

from infra import metrics
from infra.log import get_logger

log = get_logger("degrade")


class DegradeReason(str, Enum):
    """降级原因枚举（禁止裸字符串散落，便于 Grafana 聚合）。"""

    LLM_UNAVAILABLE = "llm_unavailable"
    ACCOUNTING_FAILED = "accounting_failed"
    KB_PLAN_FAILED = "kb_plan_failed"
    KB_REFINE_FAILED = "kb_refine_failed"
    SKILL_SYNC_SKIPPED = "skill_sync_skipped"
    OTHER = "other"


def degrade(reason: DegradeReason | str, *, role: str = "api", **labels: object) -> None:
    """记录一次业务/AI 降级：`nova_degraded_total{reason,role}` 自增 + 结构化 warning。"""
    r = reason.value if isinstance(reason, DegradeReason) else str(reason)
    metrics.DEGRADED.inc(r, role)
    log.warning("degraded", reason=r, role=role, **labels)


__all__ = ["DegradeReason", "degrade"]
