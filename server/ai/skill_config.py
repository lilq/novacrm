"""Skill 注册表常量/枚举白名单（W3.4 拆分，纯常量）。

从 `ai/skill_registry.py` 抽出；registry 通过导入复用，外部 `from ai.skill_registry import ...` 仍可用。
"""

from __future__ import annotations

SKILL_STATUSES = ("draft", "candidate", "gray", "active", "deprecated", "retired", "quarantined")
OVERLAY_STATES = ("pending_confirm", "effective", "rejected", "withdrawn", "needs_reconfirm", "suspended")
OVERLAY_PATCH_KEYS = {"disable", "max_effect", "autonomy", "tighten", "context_vars", "locale"}
TIGHTEN_KEYS = {"tools.deny", "max_output_items", "forbid_words", "require_human_confirm_on"}
AUTONOMY_ORDER = {"L0": 0, "L1": 1}
COOLING_HOURS = 24

__all__ = [
    "SKILL_STATUSES", "OVERLAY_STATES", "OVERLAY_PATCH_KEYS", "TIGHTEN_KEYS",
    "AUTONOMY_ORDER", "COOLING_HOURS",
]
