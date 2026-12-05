"""审批先例自动入库（AI_KB_DESIGN §3.4 / K4）。

审批进入终态（通过/驳回）后，由 worker 用**确定性模板**（非 LLM）生成可检索先例：
- 只记录事实：审批类型/业务对象/终态/参与人/意见/时间；
- source_trust=auto_derived、state=active（可被人纠正/失效）；
- 供审批预审、合同条款初筛、赢输单复盘等 AI 能力检索（kb.precedent）。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.log import get_logger
from modules.approval.models import ApprovalInstance, ApprovalTask
from modules.identity.models import SysMembership
from modules.kb.service import ingest_document

log = get_logger("kb.precedent")

_BIZ_LABEL = {"contract": "合同", "receivables": "回款", "contract_void": "合同作废",
              "target_review": "目标审核", "perf_plan": "绩效计划"}
_STATUS_LABEL = {1: "通过", 2: "驳回"}


async def ingest_approval_precedent(session: AsyncSession, tenant_id: int,
                                    instance_id: int) -> dict:
    """审批终态 → 先例空间文档（幂等：ingest_document 按 content_sha 去重）。"""
    inst = (await session.execute(
        select(ApprovalInstance).where(ApprovalInstance.id == instance_id,
                                       ApprovalInstance.tenant_id == tenant_id))).scalar_one_or_none()
    if inst is None or inst.status not in (1, 2):
        return {"ok": False, "reason": "非终态审批实例"}

    tasks = (await session.execute(
        select(ApprovalTask).where(ApprovalTask.instance_id == instance_id,
                                   ApprovalTask.tenant_id == tenant_id)
        .order_by(ApprovalTask.seq))).scalars().all()
    decisions = [t for t in tasks if t.decided_at is not None and t.comment]
    comments = "；".join(f"节点{t.seq}：{t.comment}" for t in decisions[:5]) or "（无审批意见）"
    label = _BIZ_LABEL.get(inst.biz_type, inst.biz_type)
    result = _STATUS_LABEL[inst.status]
    md = (
        f"审批先例（自动归档，供参考，不构成审批结论）\n\n"
        f"- 审批类型：{label}（{inst.biz_type}）\n"
        f"- 业务对象：{inst.biz_type}#{inst.biz_id}\n"
        f"- 审批结论：{result}\n"
        f"- 发起人：{inst.submitter_id}\n"
        f"- 审批意见：{comments}\n"
        f"- 审批实例：{inst.id}\n"
        f"- 归档时间：{inst.gmt_modify_time or inst.gmt_create_time}\n\n"
        "使用提示：先例是历史结论，仅用于同类审批的风险/口径参考；"
        "当前审批仍须按现行制度与完整材料独立判断。"
    )
    title = f"先例｜{label}审批 {inst.biz_type}#{inst.biz_id}（{result}）"
    # 权限锚定（KB §3.4 / K4）：先例可见范围 = 该审批实例的可见主体集合（发起人 + 审批人），
    # 绝不挂 p:t 租户令牌——先例内容来自一次真实审批，可见性必须随源审批收窄。
    participant_ids = {int(inst.submitter_id)} | {int(t.approver_user_id) for t in tasks}
    memberships = (await session.execute(
        select(SysMembership.id, SysMembership.user_id).where(
            SysMembership.tenant_id == tenant_id,
            SysMembership.user_id.in_(participant_ids),
            SysMembership.deleted_at.is_(None),
        )
    )).all()
    principals = [f"p:u:{uid}" for uid in sorted(participant_ids)]
    principals += [f"p:m:{mid}" for mid, _ in memberships]
    principals = sorted(set(principals))
    out = await ingest_document(
        session, tenant_id, (0, "kb-precedent"), space_key="precedent",
        title=title[:255], content=md, doc_type="txt",
        source_trust="auto_derived", data_class=2, force_state="active",
        obj_principals=principals,
    )
    log.info("approval precedent ingested", tenant=tenant_id, instance=str(instance_id),
             doc=out.get("doc_id"), duplicate=out.get("duplicate"),
             principals=len(principals))
    return {"ok": True, **out}
