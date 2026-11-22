"""AI Gateway 骨架（I0：kill switch 判点；I1 起 run_envelope + 幂等 + 装配预算）。

G0-4 全局止血（TOOLS §4 步骤 0 + §9 熔断；PRD 〔R58〕）：
- `ff_kill_switch`（平台级 sys_feature_flag）开启 → 所有 AI 入口返回 KILL.RUNNING
- rules/ 照常运行（PRD 原则 12 出口判据），业务读写不受影响
"""

from __future__ import annotations

from .policy.kernel import Effect


class KillSwitchActive(Exception):
    """AI 全局止血生效。错误码 KILL.RUNNING（不可重试，附恢复预期）。"""

    code = "KILL.RUNNING"


async def check_kill_switch(flag_checker, tenant_id: int | None = None) -> None:
    """flag_checker(tenant_id|None, flag_key) -> bool。平台级 + 本租户级任一开启即触发。

    2026-11-22：flag 写入改为租户级默认（flags.set_flag），止血判定必须两层都查，
    否则租户级 ff_kill_switch 行对 AI 入口不可见。
    """
    if await flag_checker(None, "ff_kill_switch"):
        raise KillSwitchActive()
    if tenant_id is not None and await flag_checker(tenant_id, "ff_kill_switch"):
        raise KillSwitchActive()


def effect_gate(op: str, requested: Effect) -> Effect:
    """AI 入口 Effect 闸（I0 只做 global_forbidden；I1 加四源交集与降级规则 a–e）。"""
    from .policy.kernel import declare_effect

    return declare_effect(op, requested).effect
