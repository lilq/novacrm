"""EV7 演化周期任务入口（worker/scheduler 派发；flag ff_skill_evolution 三态）。

off=完全不跑；shadow=只产草案与 improvement_run 记录（不通知不催办，观察草案质量）；
on=草案进人工审批队列。目标 skill 清单来自配置（默认只对 manifest 里的业务 skill 开放，
见 target_skills()）；LLM 调用走 Gateway（100% 过网关，与记忆抽取同款口径）。
"""
from __future__ import annotations

DEFAULT_TARGET_SKILLS = [
    "lead.evaluate", "opp.evaluate", "bid.draft_section", "win_loss.draft",
    "task.debrief", "customer.profile", "mail.draft",
]


def target_skills(extra: list[str] | None = None) -> list[str]:
    """本轮演化目标清单（可按租户/行业包扩展；不在清单内的 skill 不产草案）。"""
    out = list(DEFAULT_TARGET_SKILLS)
    for s in extra or []:
        if s not in out:
            out.append(s)
    return out


def evolution_mode(flag_value: object, env_default: str | None = None) -> str:
    """flag 值 → off/shadow/on（与 dispatch.resolve_backend 同款解析语义）。"""
    import os

    valid = {"off", "shadow", "on"}
    if flag_value is not None:
        text = str(flag_value).strip().lower()
        if text in valid:
            return text
        if text in {"1", "true", "on", "yes"}:
            return "on"
        if text in {"0", "false", "no", ""}:
            return "off"
    env = (env_default or os.getenv("NOVA_SKILL_EVOLUTION", "off")).strip().lower()
    return env if env in valid else "off"


__all__ = ["DEFAULT_TARGET_SKILLS", "evolution_mode", "target_skills"]
