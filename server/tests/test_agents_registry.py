"""Agent 注册表单测（A-03）：名册唯一事实源的结构与不变式。"""
from __future__ import annotations

import pytest

from ai.agents_registry import AgentRegistryError, active_agent_ids, agent_ids, load_agents


def test_registry_has_ten_profiles_with_m0():
    """M0 + 9 业务 Profile + 1 评测 judge（AI_EVAL §7.5）；M0 必须在册。"""
    ids = agent_ids()
    assert len(ids) == 11
    assert "m0_copilot" in ids
    assert {"a1_lead", "a2_establish", "a3_project", "a4_intel", "a5_bid",
            "a6_approval", "a7_analyst", "a8_coach", "a9_ops", "a_eval_judge"} <= ids


def test_active_matches_code_reality():
    """active ⇔ 代码真实调用点；planned 不得宣称在线。"""
    assert active_agent_ids() == {"m0_copilot", "a1_lead", "a2_establish", "a3_project", "a4_intel",
                                  "a5_bid", "a6_approval", "a7_analyst", "a8_coach", "a9_ops",
                                  "a_eval_judge"}


def test_m0_cannot_hold_write_tools():
    """M0 不持写工具（PRD §5.7.7）：max_effect=READ，且声明的工具全部为 READ 工具。"""
    from ai.contracts import load_tool_registry

    m0 = next(a for a in load_agents() if a["id"] == "m0_copilot")
    assert m0["max_effect"] == "READ"
    by_id = {t["id"]: t for t in load_tool_registry()}
    assert m0["tools"]
    assert all(by_id[t]["effect"] == "READ" for t in m0["tools"])


def test_route_keys_closed_vocabulary():
    """route_keys 引用 AI_DESIGN §8.1 的键——注册表加载即校验闭集（临场发明 = 加载失败）。"""
    legal = {"router.classify", "*.evaluate", "*.prepare", "chat.assistant", "qa.nl2sql",
             "doc.long", "extract.batch", "embed", "decision.admit", "decision.classify",
             "decision.judge", "rerank", "asr", "vision", "local.only"}
    for a in load_agents():
        assert set(a["route_keys"]) <= legal, f"{a['id']} 引用了未登记路由键"


def test_active_profiles_have_skills_with_version_or_plan():
    """active 的 skill 带 @version（代码即按此版本记账）；planned 允许裸计划名。"""
    for a in load_agents():
        if a["status"] != "active" or a["id"] == "a_eval_judge":
            continue  # 评测 judge 不是业务 Profile，无 skill 绑定
        assert a["skills"], f"{a['id']} active 但无 skill"
        for s in a["skills"]:
            if a["id"] != "m0_copilot":  # M0 的 accept.verify 无独立版本记账
                assert "@v" in s, f"{a['id']} 的 active skill 缺版本：{s}"


def test_load_rejects_bad_structure(tmp_path, monkeypatch):
    """结构非法（缺字段 / 非法枚举 / M0 持写）必须抛错——不给运行期静默降级留口。"""

    import ai.agents_registry as reg

    base = {
        "contract_version": 1,
        "agents": [{"id": "x_agent", "name": "X", "status": "active",
                    "first_avail_iteration": "I1", "queue_class": "interactive",
                    "max_effect": "READ", "skills": [], "tools": [],
                    "route_keys": ["router.classify"]}],
    }
    import yaml

    cfg = tmp_path / "agents.yaml"
    # 只 patch 一次（多次 setattr 同一目标会让 teardown 回到中间态）；测试末尾手动还原真路径
    real_config = reg._CONFIG
    monkeypatch.setattr(reg, "_CONFIG", cfg)

    def _load_with(content: dict):
        cfg.write_text(yaml.safe_dump(content, allow_unicode=True), encoding="utf-8")
        reg.load_agents.cache_clear()
        try:
            return reg.load_agents()
        finally:
            reg.load_agents.cache_clear()

    # 缺字段
    bad = {"contract_version": 1, "agents": [{k: v for k, v in base["agents"][0].items() if k != "status"}]}
    with pytest.raises(AgentRegistryError):
        _load_with(bad)
    # 非法 queue_class
    bad2 = {"contract_version": 1, "agents": [dict(base["agents"][0], queue_class="ultra")]}
    with pytest.raises(AgentRegistryError):
        _load_with(bad2)
    # M0 持写
    bad3 = {"contract_version": 1, "agents": [dict(base["agents"][0], id="m0_copilot", max_effect="AUTO_WRITE")]}
    with pytest.raises(AgentRegistryError):
        _load_with(bad3)
    # contract_version 错
    with pytest.raises(AgentRegistryError):
        _load_with({"contract_version": 99, "agents": base["agents"]})
    # 真文件仍然完好（此处仍在 monkeypatch 作用域内，须显式还原）
    monkeypatch.setattr(reg, "_CONFIG", real_config)
    reg.load_agents.cache_clear()
    assert len(load_agents()) == 11


@pytest.mark.asyncio
async def test_tenant_roster_excludes_internal_eval_agent():
    """PC/App 共用 /ai/agents：评测 judge 属平台内部组件，不得出现在租户数字员工名册。"""
    from api.routes.crm_routes import ai_agents

    payload = await ai_agents(principal=None)
    ids = [a["id"] for a in payload["data"]]
    assert "a_eval_judge" not in ids
    assert len(ids) == 10
