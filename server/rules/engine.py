"""确定性规则引擎（TECH 〔T26〕；BUILD_ITERATIONS §3 I0）。

边界（check_architecture.py AST 机检）：
- rules/ 只调 modules 服务方法，**禁止 import ai/**（AI 全关时规则照常运行，PRD 原则 12）
- 写入 actor_type=rule，与人/AI 写入在审计上区分
- 执行留痕 rule_job_log（TECH §6）

I0 首批规则（框架 + 首批）：
  - task_overdue：任务到期未完成 → status=2 逾期
  - lead_overdue_mark：线索/客户长期未跟进 → 逾期标红（last_time 超窗标记 ext.stale=true）
  - bid_window_check：商机投标窗口（estimate_bid_date 近 3 个月）超窗预警
参数（PRD §3.9 业务窗口）：有效项目窗口近 3 个月；I2 落 crm_lead_rule 表后由租户配置接管。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from infra.log import get_logger

log = get_logger("rules")

# 规则 code → 触发器事件名映射（P0-04 第二评审修正：规则 code 与事件名不必同名——
# qualify_expiry_warn 实现对应 rule.qualify_expiry 事件；未列出的规则按 f"rule.{code}" 推导。
# 机检（check_contracts）断言：每个 rule.* 事件都有注册规则且映射非空，防止「有事件无实现/有实现无事件」）
RULE_EVENT: dict[str, str] = {
    "bid_window_check": "rule.bid_window_check",
    "qualify_expiry_warn": "rule.qualify_expiry",
    "target_behind": "rule.target_behind",
    "receivable_overdue": "rule.receivable_overdue",
}


@dataclass
class RuleResult:
    rule_code: str
    affected: int = 0
    ok: bool = True
    error: str | None = None
    # 命中对象引用（P0-04：触发器事件需要对象归属——一张卡一个对象，事实包按 obj_id 装配）
    refs: list[dict] = field(default_factory=list)  # [{obj_type, obj_id}]

    @property
    def event_type(self) -> str:
        """规则结果对应的触发器事件名（RULE_EVENT 显式映射优先，否则 f"rule.{code}"）。"""
        return RULE_EVENT.get(self.rule_code) or f"rule.{self.rule_code}"


RuleFunc = Callable[[AsyncSession, int], Awaitable[RuleResult]]  # (session, tenant_id) -> result


class RuleRegistry:
    """规则注册表：每条规则 = (code, 描述, 可执行函数)。执行时按租户分片调用。"""

    def __init__(self) -> None:
        self._rules: dict[str, tuple[str, RuleFunc]] = {}

    def register(self, code: str, description: str) -> Callable[[RuleFunc], RuleFunc]:
        def deco(fn: RuleFunc) -> RuleFunc:
            if code in self._rules:
                raise ValueError(f"规则 code 重复: {code}")
            self._rules[code] = (description, fn)
            return fn

        return deco

    @property
    def codes(self) -> list[str]:
        return list(self._rules.keys())

    async def run(self, session: AsyncSession, tenant_id: int, code: str) -> RuleResult:
        desc, fn = self._rules[code]
        try:
            result = await fn(session, tenant_id)
        except Exception as exc:  # 单条规则失败不影响其他规则（fail-soft + 留痕）
            await log.aerror("rule failed", rule=code, tenant_id=tenant_id, error=str(exc))
            return RuleResult(rule_code=code, ok=False, error=str(exc))
        return result


registry = RuleRegistry()


async def run_all_rules(session: AsyncSession, tenant_id: int) -> list[RuleResult]:
    """按租户执行全部规则（scheduler/worker 按租户分片调用，单批 ≤20 租户〔O9〕I2 落地）。"""
    from .job_log import record

    results: list[RuleResult] = []
    for code in registry.codes:
        result = await registry.run(session, tenant_id, code)
        await record(session, tenant_id, result)
        results.append(result)
        if result.ok:
            await session.commit()
        else:
            await session.rollback()
    return results
