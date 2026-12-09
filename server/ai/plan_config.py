"""Plan 常量与配置（W3.4 拆分）：op 清单、低风险集、AUTO_WRITE 白名单载入。

从 `ai/plan_service.py` 抽出；plan_service 导入复用，`from ai.plan_service import PLAN_OPS...` 仍可用。
"""

from __future__ import annotations

from pathlib import Path

import yaml

from infra.log import get_logger

log = get_logger("ai.plan_config")

# AI_DESIGN §3.5 16 项权威清单（施工对表基准；12–16 号 op 业务面随 I6 消费）
PLAN_OPS = (
    "record.create", "record.update", "lead.establish", "comment.create",
    "task.recordOutcome", "task.create", "approval.submit", "approval.withdraw",
    "suggestion.decide", "mail.draft", "stage.advance",
    "bid_request.submit", "report.submit", "collision.apply",
    "config.write", "bid_doc.finalize",
)
# 低风险弱值写（v2.2 §5.10 的 L1 候选面）：委托人本人可验收——maker-checker 分级豁免面。
# 高风险 op（立项/阶段/金额/对外/治理配置）不在其列：维持「确认人 ≠ 发起人」双签。
LOW_RISK_OPS = frozenset({
    "record.create", "record.update", "comment.create", "task.create", "task.recordOutcome",
})


def _load_auto_write_config() -> tuple[frozenset[str], frozenset[str]]:
    """A-08：AUTO_WRITE 白名单的唯一载体 = `ai/config/auto_write.yaml`（此前硬编码于本模块，
    P0-12 指出的问题）。fail-closed：文件缺失/损坏 = 空白名单 = 全人工确认；试点租户名单为空
    = AUTO_WRITE 全局停用（非试点租户 L1 = 0）。"""
    path = Path(__file__).resolve().parent / "config" / "auto_write.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        ops = frozenset(data.get("auto_apply_ops") or [])
        pilots = frozenset(str(t) for t in (data.get("pilot_tenants") or []))
        return ops, pilots
    except FileNotFoundError:
        log.warning("auto_write.yaml missing——AUTO_WRITE 全停（全人工确认）")
        return frozenset(), frozenset()
    except Exception as exc:
        log.error("auto_write.yaml 损坏——AUTO_WRITE 全停", error=str(exc))
        return frozenset(), frozenset()


AUTO_APPLY_OPS, PILOT_TENANTS = _load_auto_write_config()

__all__ = ["PLAN_OPS", "LOW_RISK_OPS", "AUTO_APPLY_OPS", "PILOT_TENANTS", "_load_auto_write_config"]
