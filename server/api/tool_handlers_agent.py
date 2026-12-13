"""HM2 子代理控制面 handler（从 api/tool_handlers.py 抽出——文件大小棘轮）。

agent_list / agent_wait（READ）与 agent_interrupt（CONFIRM_WRITE——ADR-005 红线：
模型不得自动中断，走 Plan 人确认）。实现面在 ai/delegation.py，本层只做参数整形。
"""
from __future__ import annotations

import asyncio
from typing import Callable

from ai.tools.registry import ToolBadArgs, ToolCallContext
from infra.db import tenant_session


async def _agent_list(ctx: ToolCallContext, args: dict) -> dict:
    """agent_list：本 run 的委派子任务列表（delegation_tree 投影；只读）。"""
    from ai.delegation import delegation_tree

    parent_run_id = str(args.get("parent_run_id") or "").strip()
    if not parent_run_id.isdigit():
        raise ToolBadArgs("parent_run_id 必须是数字串（M0 父 run id）")
    async with tenant_session(ctx.tenant_id) as s:
        rows = await delegation_tree(s, int(parent_run_id))
    active = [r for r in rows if r["status"] in (0,)]
    return {"children": rows, "active_count": len(active),
            "status_legend": "0=running 1=ok 2=failed 3=interrupted"}


async def _agent_wait(ctx: ToolCallContext, args: dict) -> dict:
    """agent_wait：等待指定子卡落终态（轮询 delegation_tree；超时 fail-open 返回当前态）。"""
    parent_run_id = str(args.get("parent_run_id") or "").strip()
    child_run_id = str(args.get("child_run_id") or "").strip()
    if not parent_run_id.isdigit() or not child_run_id.isdigit():
        raise ToolBadArgs("parent_run_id / child_run_id 必须是数字串")
    try:
        timeout_s = max(1, min(30, int(args.get("timeout_s") or 20)))
    except (TypeError, ValueError):
        timeout_s = 20
    from ai.delegation import delegation_tree

    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    waited_ms = 0
    child: dict | None = None
    async with tenant_session(ctx.tenant_id) as s:
        while True:
            rows = await delegation_tree(s, int(parent_run_id))
            child = next((r for r in rows if r["child_run_id"] == child_run_id), None)
            if child is not None and child["status"] != 0:
                return {"child": child, "timeout": False, "waited_ms": waited_ms}
            if loop.time() >= deadline:
                return {"child": child, "timeout": True, "waited_ms": waited_ms}
            await asyncio.sleep(0.5)
            waited_ms += 500


async def _agent_interrupt(ctx: ToolCallContext, args: dict) -> dict:
    """agent_interrupt：中断子任务（CONFIRM_WRITE——走四源交集 + 幂等 + 哈希链审计全链）。"""
    from ai.delegation import delegate_interrupt

    child_run_id = str(args.get("child_run_id") or "").strip()
    if not child_run_id.isdigit():
        raise ToolBadArgs("child_run_id 必须是数字串")
    async with tenant_session(ctx.tenant_id) as s:
        out = await delegate_interrupt(s, tenant_id=ctx.tenant_id, child_run_id=int(child_run_id))
        await s.commit()
    return out


HANDLERS_AGENT: dict[str, Callable] = {
    "agent_list": _agent_list,
    "agent_wait": _agent_wait,
    "agent_interrupt": _agent_interrupt,
}
