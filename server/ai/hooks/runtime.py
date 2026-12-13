"""CC13 Hook 运行期挂载：把 ff_lifecycle_hooks + 租户配置解析进 ToolCallContext。"""
from __future__ import annotations


async def attach_hooks(ctx, *, tenant_id: int, session, flag_reader) -> None:
    """失败按关闭处理（Hook 是叠加面，配置读不到不能阻断业务）。"""
    try:
        enabled = await flag_reader(tenant_id, "ff_lifecycle_hooks")
        if not enabled:
            return
        from ai.hooks.service import load_tenant_hooks

        ctx.hooks_enabled = True
        ctx.hook_config = await load_tenant_hooks(session, tenant_id)
    except Exception as exc:  # noqa: BLE001
        from infra.log import get_logger

        await get_logger("hooks").awarning("hook attach failed, hooks off", error=str(exc))


__all__ = ["attach_hooks"]
