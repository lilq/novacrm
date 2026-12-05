"""B-W02 功能工具化第一批单测：READ 越权=0 / SKILL 引用⊆注册表 / 16 op 映射完备 / handler 绑定面。"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from ai.tools.registry import ToolCallContext, ToolPermDenied, ToolRegistry, get_registry  # noqa: E402


def test_skill_tools_allow_subset_of_registry():
    """SKILL.md 引用 ⊆ 注册表（SKILLS §7.2；机检同源行为的单测形态）。"""
    from ai.contracts import load_tool_registry
    from ai.skill_loader import load_skills

    ids = {t["id"] for t in load_tool_registry()}
    for sid, spec in load_skills().items():
        assert set(spec.tools_allow or []) <= ids, f"{sid} 引用未注册工具"


def test_plan_ops_have_explicit_mapping():
    """PLAN_OPS 16 op 每项在 OP_TOOL 有键——值可为 None（显式留痕），不允许缺失。"""
    from ai.plan_service import OP_TOOL, PLAN_OPS

    for op in PLAN_OPS:
        assert op in OP_TOOL, f"op {op} 缺 OP_TOOL 键（静默缺失不允许）"
    mapped = {op for op, t in OP_TOOL.items() if t}
    assert len(mapped) >= 11, f"B-W02 后可达 op 应 ≥11，实际 {len(mapped)}"


def test_first_batch_registration_and_binding():
    """第一批：READ 14 + CW 12 注册；READ 14 handler 全绑（catalog 过滤的前提）。"""
    from api.tool_handlers import register_all

    register_all()  # 绑定 handler（api 启动组装点；单测进程需显式调用）
    reg = get_registry()
    specs = {s["id"]: s for s in reg.list_specs()}
    read_ids = {"crm.lead.read", "crm.customer.read", "crm.contact.read", "crm.opportunity.read",
                "crm.activity.read", "crm.task.read", "crm.contract.read", "crm.receivable.read",
                "crm.invoice.read", "approval.read", "bid.read", "report.read", "config.read", "kb.search"}
    assert read_ids <= set(specs), f"READ 批缺注册: {read_ids - set(specs)}"
    assert all(specs[i]["handler_bound"] for i in read_ids), "READ 14 必须全绑 handler"
    assert specs["crm.lead.create"]["effect"] == "CONFIRM_WRITE", "crm.lead.create 必须 CW（P0-9 先补）"
    assert specs["crm.lead.create"]["handler_bound"], "crm.lead.create handler 必须绑定（SKILL.md 引用面）"


async def test_read_tool_scope_enforcement(db_ready):
    """READ 越权 = 0：scope=1 的会话读他人线索 → PERM_DENIED（越权与不存在不可区分）。"""
    from api.tool_handlers import register_all
    from infra.db import tenant_session
    from infra.snowflake import new_id
    from modules.crm.models import CrmLead

    register_all()
    owner, other = 910001, 910002
    async with tenant_session(910000) as s:  # RLS：写经绑定租户会话（WITH CHECK）
        s.add(CrmLead(id=new_id(), tenant_id=910000, project_name="B2越权用例",
                      lead_unique_code=f"B2{new_id()}", owner_user_id=owner))
        await s.commit()
    from api.tool_handlers import register_all as _ra

    _ra()
    ctx = ToolCallContext(run_id=1, tenant_id=910000, user_id=other,
                          permissions={"crm": ["read"]}, caller_tokens=[], data_scope=1)
    handler = get_registry()._tools["crm.lead.read"].handler
    # 列表检索：他人行被数据范围闸过滤 → 空列表（无权对象不出现）；按 id 读详情 → PERM_DENIED
    out_other = await handler(ctx, {"keyword": "B2越权用例"})
    assert out_other["items"] == [], "scope=1 不得看到他人线索"
    lead_id = (await handler(ToolCallContext(run_id=1, tenant_id=910000, user_id=910001,
                                             permissions={"crm": ["read"]}, caller_tokens=[], data_scope=1),
                             {"keyword": "B2越权用例"}))["items"][0]["id"]
    with pytest.raises(ToolPermDenied):
        await handler(ctx, {"lead_id": lead_id})
    # 本人按 id 可读
    ctx_me = ToolCallContext(run_id=1, tenant_id=910000, user_id=owner,
                             permissions={"crm": ["read"]}, caller_tokens=[], data_scope=1)
    out = await handler(ctx_me, {"lead_id": lead_id})
    assert out["items"], "本人 scope 应能看到自己的线索"


async def test_read_tool_filters_and_field_mapping(db_ready):
    """READ 工具回归：id 参数名、schema 过滤与模型字段映射必须真实生效（2026-12-05）。"""
    from api.tool_handlers import register_all
    from infra.db import tenant_session
    from infra.snowflake import new_id
    from modules.crm.models import (
        CrmActivity, CrmContract, CrmCustomer, CrmInvoice, CrmOpportunity, CrmReceivables,
    )

    register_all()
    tid, owner = 911000, 911001
    async with tenant_session(tid) as s:
        cust = CrmCustomer(id=new_id(), tenant_id=tid, customer_code=f"C{new_id()%10**8:08d}",
                           customer_name="字段客户", owner_user_id=owner)
        s.add(cust)
        await s.flush()
        opp = CrmOpportunity(id=new_id(), tenant_id=tid, project_name="字段商机",
                             customer_id=cust.id, owner_user_id=owner)
        s.add(opp)
        await s.flush()
        act = CrmActivity(id=new_id(), tenant_id=tid, activity_type=3,
                          activity_type_id=opp.id, content="目标跟进", creator_id=owner)
        contract = CrmContract(id=new_id(), tenant_id=tid, opp_id=opp.id, customer_id=cust.id,
                               name="字段合同", money=1000)
        recv = CrmReceivables(id=new_id(), tenant_id=tid, contract_id=contract.id, money=500)
        inv = CrmInvoice(id=new_id(), tenant_id=tid, contract_id=contract.id, money=486512,
                         invoice_apply_number="INV-FIELD")
        s.add_all([act, contract, recv, inv])
        await s.commit()

    ctx = ToolCallContext(run_id=1, tenant_id=tid, user_id=owner,
                          permissions={"crm": ["read"]}, caller_tokens=[], data_scope=3)
    reg = get_registry()

    out = await reg.call(ctx, "crm.opportunity.read", {"opp_id": str(opp.id)})
    assert len(out["items"]) == 1 and out["items"][0]["project_name"] == "字段商机"

    out = await reg.call(ctx, "crm.activity.read", {
        "activity_type": 3, "activity_type_id": str(opp.id), "limit": 10})
    assert [i["content"] for i in out["items"]] == ["目标跟进"], "activity_type_id 过滤不得被忽略"

    out = await reg.call(ctx, "crm.contract.read", {"contract_id": str(contract.id)})
    assert out["items"][0]["name"] == "字段合同" and float(out["items"][0]["money"]) == 1000

    out = await reg.call(ctx, "crm.receivable.read", {"receivable_id": str(recv.id)})
    assert out["items"][0]["contract_id"] == contract.id
    assert float(out["items"][0]["money"]) == 500

    out = await reg.call(ctx, "crm.invoice.read", {"invoice_id": str(inv.id)})
    assert out["items"][0]["invoice_apply_number"] == "INV-FIELD"
    assert out["items"][0]["money"] == 480000.0, "发票金额必须按 read 权限脱敏"


async def test_write_tool_idempotent_by_db_ledger(db_ready):
    """DB 幂等账本：同 run+tool+args 重放只执行一次，第二次读回首结果。"""
    from sqlalchemy import text

    from infra.db import tenant_session
    from infra.snowflake import new_id

    calls: list[dict] = []

    async def fake(ctx, args):
        calls.append(dict(args))
        return {"task_id": "idem-task"}

    reg = ToolRegistry()
    reg.load()
    reg.register_handler("crm.task.create", fake)
    run_id = new_id()
    ctx = ToolCallContext(run_id=run_id, tenant_id=912000, user_id=1,
                          permissions={"crm": ["write"]}, caller_tokens=[], data_scope=3)
    out1 = await reg.call(ctx, "crm.task.create", {"title": "幂等"})
    out2 = await reg.call(ctx, "crm.task.create", {"title": "幂等"})
    assert out1["task_id"] == "idem-task"
    assert out2.get("replayed") is True and out2["task_id"] == "idem-task"
    assert len(calls) == 1, "DB 幂等账本未阻止重复执行"
    async with tenant_session(912000) as s:
        row = (await s.execute(text(
            "SELECT state, result FROM ai_tool_idempotency "
            "WHERE tenant_id = 912000 AND run_id = :r"), {"r": run_id})).mappings().first()
        assert row and row["state"] == "completed"
        assert row["result"]["task_id"] == "idem-task"


async def test_invoice_read_masks_amount(db_ready):
    """crm.invoice.read 脱敏：read 权限下金额只保留数量级（尾数清零）。"""
    from api.tool_handlers import _mask_amount  # noqa: F401

    assert _mask_amount(486_512.0) == 480_000.0   # floor 到万位
    assert _mask_amount(96.0) == 96.0             # 两位数不缩（digits=1）
    assert _mask_amount(None) is None
