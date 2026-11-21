"""确定性规则引擎（TECH 〔T26〕）：AI 关闭时照常运行；禁止 import ai/（AST 机检）。"""

from .engine import registry, run_all_rules, RuleResult

# import 副作用：注册首批规则（逾期标红 / 任务到期 / 超窗检测）
from . import rules_builtin  # noqa: F401

__all__ = ["registry", "run_all_rules", "RuleResult"]
