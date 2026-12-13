"""触发器事实包与代码置信度单测（2026-12 修复批次）。

覆盖：
- 〔R30〕`_code_confidence`：结构齐全 + 数字接地才给高置信；编造数字必须显著降低；
- 事件 payload 归一（只带 task_id 的任务完成事件）；
- 目标落后/月度绩效事实包使用真实表结构（此前引用不存在的 perf_assessment.target_id）。
"""
from __future__ import annotations

import pytest

from worker.trigger_tasks import _code_confidence, _fact_pack


def test_code_confidence_rewards_grounded_numbers():
    facts = {"estimate_amount": 1200000, "stage_code": "bidding"}
    value = {"conclusion": "有风险", "reason": "金额 1200000 与阶段 bidding 不匹配",
             "next_step": "补全金额后复核", "score": 70}
    assert _code_confidence(value, facts) >= 0.8


def test_code_confidence_penalises_fabricated_numbers():
    facts = {"estimate_amount": 1200000}
    fabricated = {"conclusion": "有风险", "reason": "金额 9999999 异常", "next_step": "人工复核"}
    grounded = {"conclusion": "有风险", "reason": "金额 1200000 异常", "next_step": "人工复核"}
    assert _code_confidence(fabricated, facts) < _code_confidence(grounded, facts)
    assert _code_confidence(fabricated, facts) < 0.6


def test_code_confidence_requires_structure():
    assert _code_confidence({}, {}) < 0.5
    assert _code_confidence({"conclusion": ""}, {}) < 0.5


@pytest.mark.db
@pytest.mark.asyncio
async def test_fact_pack_task_payload_normalisation(db_ready):
    """手动任务完成事件只带 task_id：事实包必须按 crm_task 装配，而不是空跑模型。"""
    from infra.db import tenant_session
    from infra.snowflake import new_id
    from modules.crm.models import CrmTask

    tid = 935001
    task_id = new_id()
    async with tenant_session(tid) as s:
        s.add(CrmTask(id=task_id, tenant_id=tid, title="触发器验收任务", owner_user_id=940001,
                      status=1, complete_note="已完成，客户确认方案"))
        await s.commit()

    async with tenant_session(tid) as s:
        facts = await _fact_pack(s, "task.completed_debrief", {"task_id": str(task_id)}, tid)

    assert facts["_complete"] is True
    assert facts["obj_type"] == "crm_task"
    assert facts["obj_id"] == int(task_id)
    assert facts["task_title"] == "触发器验收任务"
    assert facts["signal"]["type"] == "task_completed"


@pytest.mark.db
@pytest.mark.asyncio
async def test_fact_pack_lead_includes_duplicate_candidates(db_ready):
    """A1「评估与去重建议」：同一招标编号/相似项目名必须进入 duplicate_candidates（模型判断、人执行）。"""
    from sqlalchemy import text

    from infra.db import tenant_session
    from infra.snowflake import new_id
    from modules.crm.models import CrmLead

    tid = 935003
    first_id, second_id = new_id(), new_id()
    async with tenant_session(tid) as s:
        # 固定租户跨轮复用：先清旧行，否则候选列表被历史数据占满（测试确定性）
        await s.execute(text("DELETE FROM crm_lead WHERE tenant_id = :t"), {"t": tid})
        await s.commit()
    async with tenant_session(tid) as s:
        s.add(CrmLead(id=first_id, tenant_id=tid, lead_unique_code=f"L{first_id}",
                      project_name="滨江幕墙改造工程", tender_code="ZB-2026-001",
                      owner_user_id=940003))
        s.add(CrmLead(id=second_id, tenant_id=tid, lead_unique_code=f"L{second_id}",
                      project_name="滨江幕墙改造工程二期", tender_code="ZB-2026-001",
                      owner_user_id=940003))
        await s.commit()

    async with tenant_session(tid) as s:
        facts = await _fact_pack(s, "lead.created", {"obj_type": "crm_lead", "obj_id": first_id}, tid)

    assert facts["_complete"] is True
    ids = {c["id"] for c in facts["duplicate_candidates"]}
    assert str(second_id) in ids


@pytest.mark.db
@pytest.mark.asyncio
async def test_fact_pack_approval_includes_document_projection(db_ready):
    """审批预审事实包必须带单据关键要素（document）——只给 biz_type/biz_id 时 AI 无法审金额/日期。"""
    from infra.db import tenant_session
    from infra.snowflake import new_id
    from modules.approval.models import ApprovalInstance, ApprovalTask
    from modules.crm.models import CrmContract

    tid = 935004
    contract_id, inst_id = new_id(), new_id()
    async with tenant_session(tid) as s:
        s.add(CrmContract(id=contract_id, tenant_id=tid, opp_id=1, customer_id=2,
                          name="审批验收合同", money=680000, lifecycle_status=0, check_status=1))
        s.add(ApprovalInstance(id=inst_id, tenant_id=tid, flow_id=1, biz_type="contract",
                               biz_id=contract_id, submitter_id=940004, status=0, current_seq=1))
        s.add(ApprovalTask(id=new_id(), tenant_id=tid, instance_id=inst_id, node_id=1, seq=1,
                           approver_user_id=940005, status=0))
        await s.commit()

    async with tenant_session(tid) as s:
        facts = await _fact_pack(s, "approval.submitted",
                                 {"obj_type": "approval", "instance_id": str(inst_id)}, tid)

    assert facts["_complete"] is True
    assert facts["document"]["contract_name"] == "审批验收合同"
    assert facts["document"]["money"] == 680000.0
    assert facts["owner_user_id"] == 940005  # 卡片仅审批人可见


@pytest.mark.db
@pytest.mark.asyncio
async def test_fact_pack_monthly_perf_uses_real_schema(db_ready):
    """月度绩效事实包：perf_assessment 无 target_id/actual_value（真实列），
    目标/达成从 perf_target + perf.service.actual_value 取；不再静默空事实。"""
    from infra.db import tenant_session
    from infra.snowflake import new_id
    from modules.identity.models import SysUser
    from modules.perf.models import PerfAssessment, PerfTarget

    tid, uid = 935002, new_id()
    period = "2026-12"
    async with tenant_session(tid) as s:
        s.add(SysUser(id=uid, password_hash="x", realname="绩效验收员"))
        s.add(PerfTarget(id=new_id(), tenant_id=tid, owner_type=5, owner_id=uid,
                         period=period, dimension=1, amount=100000, status=2))
        s.add(PerfAssessment(id=new_id(), tenant_id=tid, period=period, user_id=uid,
                             self_total=88, manager_total=90, status=2))
        await s.commit()

    async with tenant_session(tid) as s:
        facts = await _fact_pack(s, "report.monthly_perf", {"period": period}, tid)

    assert facts["_complete"] is True
    assert facts["kind"] == "monthly_perf" and facts["period"] == period
    member = next(m for m in facts["members"] if m["user_id"] == str(uid))
    assert member["name"] == "绩效验收员"
    assert member["target"] == 100000.0
    assert member["actual"] == 0.0  # 无合同/回款/商机数据，实际达成由代码算 0
    assert member["rate"] == 0.0
    assert member["self_total"] == 88.0 and member["manager_total"] == 90.0
