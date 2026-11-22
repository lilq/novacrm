"""规则引擎注册表：首批规则注册完整、code 不重复、架构边界（PRD 原则 12）。"""

import rules  # noqa: F401  # import 副作用：注册首批规则
from rules.engine import registry


def test_first_batch_rules_registered():
    """I0 首批三条：任务逾期 / 线索超期标红 / 投标超窗。"""
    assert set(registry.codes) >= {"task_overdue", "lead_stale_mark", "bid_window_check"}


def test_duplicate_rule_code_rejected():
    import pytest

    with pytest.raises(ValueError, match="重复"):

        @registry.register("task_overdue", "重复注册应报错")
        async def _dup(session, tenant_id):  # pragma: no cover
            raise NotImplementedError


def test_rules_do_not_import_ai():
    """rules/ 不依赖 ai/（AI 全关时规则照常运行；与 check_architecture AST 同口径）。"""
    import ast

    from rules import engine, rules_builtin

    for mod in (engine, rules_builtin):
        tree = ast.parse(open(mod.__file__, encoding="utf-8").read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(a.name.split(".")[0] != "ai" for a in node.names), f"{mod.__name__} 违规 import ai"
            if isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] != "ai", f"{mod.__name__} 违规 from ai import"
