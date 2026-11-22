"""Taskiq worker 入口（TECH 〔T60〕：Taskiq + taskiq-redis 连 Valkey；OPS §1.2 三档队列）。

启动：`taskiq worker worker.main:broker`（compose 按档注入 TASKIQ_QUEUE，I2 起三档拆分）。
I0 单 worker（interactive 队列）。
"""

from __future__ import annotations

from taskiq_redis import ListQueueBroker

from infra.config import get_settings

# redis:// 协议兼容 Valkey（TECH 〔T61〕）
# socket_timeout=None：redis-py 8 阻塞池默认 5s 读超时，会打断 brpop 长阻塞（worker 崩溃循环根因，
# 2026-11-22 修复——此前 worker 静默 crash-loop，接 scheduler 调度后才暴露）
broker = ListQueueBroker(url=get_settings().valkey_url, socket_timeout=None)


def _ensure_repo_on_path() -> None:
    """把 /app 加回 sys.path（任务执行时调用）。

    原因：taskiq CLI 的 import_object 用 add_cwd_in_path 上下文临时加 cwd，导入 broker 后
    又从 sys.path 移除——fork 子进程继承的 sys.path **不含 /app**，任务体内 `import rules`
    报 ModuleNotFoundError（2026-11-22 修复）。模块顶层自举会在导入期被该上下文清掉，
    必须在任务执行时兜底。
    """
    import sys
    from pathlib import Path

    root = str(Path(__file__).resolve().parent.parent)
    if root not in sys.path:
        sys.path.insert(0, root)


@broker.task
async def run_rules_for_tenant(tenant_id: int) -> list[dict]:
    """规则作业（按租户入队；PRD 原则 12：AI 全关照常运行，actor_type=rule）。"""
    _ensure_repo_on_path()
    import rules  # noqa: F401  # import 副作用：注册首批规则
    from infra.db import get_session_factory
    from rules.engine import run_all_rules

    factory = get_session_factory()
    async with factory() as session:
        results = await run_all_rules(session, tenant_id)
    return [{"rule": r.rule_code, "affected": r.affected, "ok": r.ok} for r in results]
