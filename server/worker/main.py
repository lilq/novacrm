"""Taskiq worker 入口（TECH 〔T60〕：Taskiq + taskiq-redis 连 Valkey；OPS §1.2 三档队列）。

启动：`taskiq worker worker.main:broker`（compose 按档注入 TASKIQ_QUEUE，I2 起三档拆分）。
I0 单 worker（interactive 队列）。
"""

from __future__ import annotations

from taskiq_redis import ListQueueBroker

from infra.config import get_settings

# redis:// 协议兼容 Valkey（TECH 〔T61〕）
broker = ListQueueBroker(url=get_settings().valkey_url)


@broker.task
async def run_rules_for_tenant(tenant_id: int) -> list[dict]:
    """规则作业（按租户入队；PRD 原则 12：AI 全关照常运行，actor_type=rule）。"""
    import rules  # noqa: F401  # import 副作用：注册首批规则
    from infra.db import get_session_factory
    from rules.engine import run_all_rules

    factory = get_session_factory()
    async with factory() as session:
        results = await run_all_rules(session, tenant_id)
    return [{"rule": r.rule_code, "affected": r.affected, "ok": r.ok} for r in results]
