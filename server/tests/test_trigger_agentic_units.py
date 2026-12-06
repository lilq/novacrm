"""V3-P0-2 调查式评估单测：证据加分、复评取优、失败保留首轮。"""
import pytest

from worker import trigger_tasks as tt


def test_code_confidence_rewards_investigation_sources():
    value = {"conclusion": "风险偏高", "reason": "客户预算未确认", "next_step": "约客户确认"}
    base = tt._code_confidence(value, {"title": "项目A"})
    enriched = tt._code_confidence(value, {
        "title": "项目A",
        "investigation_memories": [{"content": "承诺月底确认"}],
        "investigation_kb": [{"title": "先例", "quote": "预算未确认需升级"}],
    })
    assert enriched > base
    assert enriched - base == pytest.approx(0.08, abs=0.001)


@pytest.mark.asyncio
async def test_investigate_prefers_second_pass_when_improved(monkeypatch):
    async def mem(session, *, p, anchors, query, k, include_user=False):
        return [{"value_text": "客户曾承诺月底前确认预算", "id": "m1"}]

    async def kb(session, tenant_id, user_id, query, *, space_key=None, k=4):
        return {"hits": [{"title": "类似项目复盘", "quote": "预算未确认时应升级", "doc_id": 7, "seq": 2}]}

    async def infer(tenant_id, agent_id, skill_id, facts, *, skill_spec=None):
        assert facts.get("investigation_memories")
        return ({"conclusion": "预算风险高", "reason": "承诺未兑现", "next_step": "升级确认"},
                0.68, False, {"tokens_in": 10, "tokens_out": 5, "latency_ms": 50, "model": "m2"})

    from modules.memory import service as memsvc
    from modules.kb import service as kbsvc
    monkeypatch.setattr(memsvc, "search", mem)
    monkeypatch.setattr(kbsvc, "search", kb)
    monkeypatch.setattr(tt, "_infer", infer)

    value, conf, degraded, meta, steps, info = await tt._investigate(
        None, tenant_id=1, agent_id="a1_lead", skill_id="lead.evaluate",
        facts={"owner_user_id": 9, "obj_type": "crm_lead", "obj_id": 3, "title": "项目A"},
        skill_spec=None,
        first_value={"conclusion": "待确认", "reason": "信息少", "next_step": "补资料"},
        first_confidence=0.55,
        first_meta={"tokens_in": 4, "tokens_out": 2, "latency_ms": 20, "model": "m1"},
    )
    assert degraded is False
    assert conf == 0.68
    assert info["used"] == "second" and info["degraded"] is False
    assert len(steps) == 2
    assert meta["tokens_in"] == 14 and meta["tokens_out"] == 7 and meta["latency_ms"] == 70
    assert value["investigation"]["sources"]


@pytest.mark.asyncio
async def test_investigate_keeps_first_when_no_evidence(monkeypatch):
    async def empty(session, *args, **kwargs):
        return []

    async def empty_kb(session, *args, **kwargs):
        return {"hits": []}

    from modules.memory import service as memsvc
    from modules.kb import service as kbsvc
    monkeypatch.setattr(memsvc, "search", empty)
    monkeypatch.setattr(kbsvc, "search", empty_kb)

    first = {"conclusion": "首轮", "reason": "r", "next_step": "n"}
    value, conf, degraded, meta, steps, info = await tt._investigate(
        None, tenant_id=1, agent_id="a1_lead", skill_id="lead.evaluate",
        facts={"owner_user_id": 9, "obj_type": "crm_lead", "obj_id": 3, "title": "项目A"},
        skill_spec=None, first_value=first, first_confidence=0.55,
        first_meta={"tokens_in": 4},
    )
    assert value["conclusion"] == "首轮"
    assert conf == 0.55
    assert info["degraded"] is True and info["reason"] == "no_evidence"
    assert all(s["ok"] is True for s in steps)


@pytest.mark.asyncio
async def test_investigate_keeps_first_when_second_degraded(monkeypatch):
    async def mem(session, **kwargs):
        return [{"value_text": "有历史", "id": "m1"}]

    async def kb(session, *args, **kwargs):
        return {"hits": []}

    async def infer(*args, **kwargs):
        return ({"conclusion": "规则占位", "reason": "LLM unavailable", "next_step": "人工"},
                None, True, {"degraded_reason": "LLM unavailable"})

    from modules.memory import service as memsvc
    from modules.kb import service as kbsvc
    monkeypatch.setattr(memsvc, "search", mem)
    monkeypatch.setattr(kbsvc, "search", kb)
    monkeypatch.setattr(tt, "_infer", infer)

    first = {"conclusion": "首轮", "reason": "r", "next_step": "n"}
    value, conf, degraded, meta, steps, info = await tt._investigate(
        None, tenant_id=1, agent_id="a1_lead", skill_id="lead.evaluate",
        facts={"owner_user_id": 9, "obj_type": "crm_lead", "obj_id": 3, "title": "项目A"},
        skill_spec=None, first_value=first, first_confidence=0.55,
        first_meta={"tokens_in": 4},
    )
    assert degraded is False and conf == 0.55
    assert value["conclusion"] == "首轮"
    assert info["degraded"] is True and info["reason"] == "second_pass_degraded"
