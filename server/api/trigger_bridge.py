"""触发器桥（B-R02 组装层）：业务事件 → 引擎规则匹配 → taskiq 下发。

为什么这层存在：modules 禁 import ai/（G0-2），worker.main 的 broker import 链含 ai——
业务路由（api/routes）不能直接 send；api/trigger_bridge 同时 import 双方，与 tool_handlers
同属「组装层」豁免面。业务代码只调 dispatch_event(event_type, tenant_id, payload)。
"""
from __future__ import annotations

from modules.trigger.engine import check_daily_cap, incr_daily, match


async def dispatch_event(event_type: str, tenant_id: int, payload: dict | None = None) -> list[str]:
    """业务事件入口：规则匹配 → daily_cap → taskiq 下发（queue_class 决定 standard/batch 队列）。

    异常不逃逸（触发器故障不阻断业务主流程；留告警日志）。
    返回下发成功的 rule_id 列表（可演示性：E2E 断言非空）。"""
    out: list[str] = []
    try:
        cards = match(event_type, payload)
        if not cards:
            return out
        # taskiq 0.13：调用面 = 装饰后的 task 对象（.kiq 入队）；broker 本体无 kiq 方法
        from worker.main import run_trigger, run_trigger_batch, run_trigger_std

        tasks = {"interactive": run_trigger, "standard": run_trigger_std, "batch": run_trigger_batch}
        for card in cards:
            if await check_daily_cap(tenant_id, card["rule_id"], card["daily_cap"]):
                continue  # 每租户每日上限（不打扰预算）
            task = tasks.get(card.get("queue_class") or "standard", run_trigger_std)
            await task.kiq(tenant_id=tenant_id, card=card)
            await incr_daily(tenant_id, card["rule_id"])
            out.append(card["rule_id"])
    except Exception as exc:
        from infra.log import get_logger

        await get_logger("trigger.bridge").awarning("dispatch failed", trigger_event=event_type, error=str(exc))
    return out
