"""运行期守卫阈值与载荷（CC2/CC7/CC8）：环境可覆盖，租户 overlay 只收窄不放宽。

从 `multi_step.py` 拆出（文件大小棘轮）：纯函数、无 IO，便于单测与复用。
"""
from __future__ import annotations

import os

from ai.tools.spec import ToolPermDenied

TOOL_RESULT_TTL_DEFAULT = 6
DENIAL_REMIND_AT_DEFAULT = 3
DENIAL_BREAK_AT_DEFAULT = 8


def denial_remind_at() -> int:
    try:
        return max(1, int(os.environ.get("NOVA_DENIAL_REMIND", "") or DENIAL_REMIND_AT_DEFAULT))
    except ValueError:
        return DENIAL_REMIND_AT_DEFAULT


def denial_break_at() -> int:
    try:
        return max(denial_remind_at(),
                   int(os.environ.get("NOVA_DENIAL_BREAK", "") or DENIAL_BREAK_AT_DEFAULT))
    except ValueError:
        return DENIAL_BREAK_AT_DEFAULT


def denial_payload(exc: ToolPermDenied) -> dict:
    code = getattr(exc, "reason_code", None) or exc.code
    hint = getattr(exc, "hint", "") or ""
    return {"error": str(exc)[:200], "code": code, "hint": hint, "denied": True}


def tool_result_ttl() -> int:
    try:
        return max(1, int(os.environ.get("NOVA_TOOL_RESULT_TTL_TURNS", "") or TOOL_RESULT_TTL_DEFAULT))
    except ValueError:
        return TOOL_RESULT_TTL_DEFAULT


def ask_disabled_payload() -> dict:
    """CC7：ff_ask_user=off 时对 ask_user 调用的确定性拒绝（不挂起、不放宽）。"""
    return {
        "error": "run 内提问未启用（ff_ask_user）",
        "code": "ASK.DISABLED", "ask_user": False,
        "hint": "不要在答案中假设关键字段；请结束并说明需补充的信息",
    }


__all__ = ["denial_remind_at", "denial_break_at", "denial_payload", "tool_result_ttl",
           "ask_disabled_payload", "TOOL_RESULT_TTL_DEFAULT", "DENIAL_REMIND_AT_DEFAULT",
           "DENIAL_BREAK_AT_DEFAULT"]
