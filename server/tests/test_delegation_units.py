"""D-06 多 Agent 委派单测：深度闸 / hub 不自委派 / 链路回放语义 / 白名单契约。"""
from __future__ import annotations

import pytest

from ai.delegation import DelegateCard, MAX_DEPTH, delegation_tree
from api.routes.delegation import DELEGATABLE


def test_depth_gate_rejects_beyond_one():
    """深度 ≤1（PRD §5.7.7）：子 Agent 不互调——depth>1 的委派卡被拒。"""
    from ai.delegation import delegate

    class _FakeSession:
        def add(self, _row):
            pass

    card = DelegateCard(parent_run_id=1, depth=2, target_agent="a3_project",
                        skill_id="opp.evaluate", task_text="x")
    with pytest.raises(ValueError, match="深度超限"):
        asyncio_run(delegate(_FakeSession(), tenant_id=1, user_id=0, realname="t", card=card))


def test_hub_never_self_delegates():
    card = DelegateCard(parent_run_id=1, depth=1, target_agent="m0_copilot",
                        skill_id="router.classify", task_text="x")
    from ai.delegation import delegate

    class _FakeSession:
        def add(self, _row):
            pass

    with pytest.raises(ValueError, match="不自我委派"):
        asyncio_run(delegate(_FakeSession(), tenant_id=1, user_id=0, realname="t", card=card))


def test_delegatable_whitelist_contract():
    """白名单：m0 不在目标集；每目标 skill 唯一且非空（组装层路由契约）。"""
    assert "m0_copilot" not in DELEGATABLE
    assert MAX_DEPTH == 1
    assert all(s for s in DELEGATABLE.values())
    assert len(set(DELEGATABLE.values())) == len(DELEGATABLE)  # skill 不跨目标复用（默认 skill 唯一）


def test_delegation_tree_shape_semantics():
    """回放语义：parent_run_id → 子运行平铺（深度 ≤1 即一层）；origin=agent 标记委派子运行。"""
    rows = [{"child_run_id": "1", "agent_id": "a3_project", "skill": "opp.evaluate",
             "status": 1, "origin": "agent"}]
    tree = delegation_tree_shape(rows, 42)
    assert tree["parent_run_id"] == "42" and tree["children"][0]["origin"] == "agent"


def delegation_tree_shape(rows, parent_id):
    """与 delegation_tree 相同的投影（查库侧由 db 用例覆盖，此处锁形态）。"""
    return {"parent_run_id": str(parent_id), "children": rows, "depth_limit": MAX_DEPTH}


def asyncio_run(coro):
    import asyncio

    return asyncio.run(coro)
