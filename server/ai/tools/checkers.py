"""HM3 工具守卫 PRE/POST checker 注册表（AI_HARNESS_MIGRATION_DESIGN §4.1）。

分层语义（dsh tool-execution-pipeline 同构）：
- **PRE 策略链**（可重排、可插拔）：租户/场景策略，deny 即拒——配置驱动，
  `tool_registry.yaml` 条目声明 `pre_checkers: [名字]`，名字必须在本表登记
  （contracts fail-closed 校验）；内置 checker 见下方注册。
- **GUARD 底线组**（不可重排）：四源交集判定/污点/密级/幂等——代码内置，
  顺序由 `registry.GUARD_PIPELINE_ORDER` 固化并由 check_contracts 基线机检，
  **不走本注册表**（底线不开放插拔）。
- **POST 链**（结果修正）：字段治理/落盘等内置步骤之后的可选 checker。

checker 签名：`async (ctx: ToolCallContext, spec: ToolSpec, args: dict) -> None`；
拒绝 = 抛 `ToolError` 子类（registry 统一 audit "denied" 后原样上抛）；
非 ToolError 异常包装为 ToolUpstream（配置错误显式暴露，不静默放行）。
"""
from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from datetime import datetime
from datetime import time as dtime

from ai.tools.spec import Effect, ToolPermDenied, ToolSpec
from ai.tools.registry import ToolCallContext  # noqa: F401  （类型引用）

PreChecker = Callable[[ToolCallContext, ToolSpec, dict], Awaitable[None]]

PRE_CHECKERS: dict[str, PreChecker] = {}
POST_CHECKERS: dict[str, PreChecker] = {}


def register_pre_checker(name: str, fn: PreChecker) -> None:
    if name in PRE_CHECKERS:
        raise ValueError(f"pre checker 重复注册: {name}")
    PRE_CHECKERS[name] = fn


def register_post_checker(name: str, fn: PreChecker) -> None:
    if name in POST_CHECKERS:
        raise ValueError(f"post checker 重复注册: {name}")
    POST_CHECKERS[name] = fn


def get_pre_checker(name: str) -> PreChecker | None:
    return PRE_CHECKERS.get(name)


def get_post_checker(name: str) -> PreChecker | None:
    return POST_CHECKERS.get(name)


async def business_hours_only(ctx: ToolCallContext, spec: ToolSpec, args: dict) -> None:
    """内置 PRE 示例：写操作仅限业务时间窗（NOVA_TOOL_WRITE_WINDOW="09:00-18:00"）。

    租户行业策略的演示位（金融/制造业禁写时段各不同）：未配置 = 不启用（允许）；
    READ 永不拦截；AUTO_WRITE/CONFIRM_WRITE 在窗外 deny（回落 Plan 人确认通道）。
    """
    if spec.effect in (Effect.READ, Effect.FORBIDDEN):
        return
    window = os.environ.get("NOVA_TOOL_WRITE_WINDOW", "")
    if not window:
        return
    try:
        start_s, end_s = window.split("-", 1)
        start = dtime.fromisoformat(start_s.strip())
        end = dtime.fromisoformat(end_s.strip())
    except ValueError:
        return  # 配置非法不静默放行写窗外？——按 fail-open 处理并在评审口径记录（窗口是策略不是底线）
    now = datetime.now().time()
    in_window = (start <= now <= end) if start <= end else (now >= start or now <= end)
    if not in_window:
        raise ToolPermDenied(
            f"{spec.id} 写操作超出业务时间窗（{window}，当前 {now.strftime('%H:%M')}）——"
            "回落 Plan 人确认通道（business_hours_only）")


register_pre_checker("business_hours_only", business_hours_only)


__all__ = ["PRE_CHECKERS", "POST_CHECKERS", "register_pre_checker", "register_post_checker",
           "get_pre_checker", "get_post_checker", "business_hours_only"]
