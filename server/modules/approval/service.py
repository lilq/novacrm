"""审批流引擎（I5；TECH §5 权威语义；ITERATIONS §8 审批中心）。

v1 范围（ADR 登记）：
- biz_type：contract / receivables（contract_void 等随商务迭代补）；集团审批组节点随 I7
- node_type：dept_manager（部门负责人，v1 解析=租户管理员兜底）与 users_or（指定人或签）
- 提交（同单据同时刻唯一进行中实例）、撤回（仅进行中且本人发起）、同意/拒绝（拒绝必填理由）
- 通过/拒绝回调业务（contract lifecycle 0→1 / receivables check_status + 合同 received_money 回写）
- 审批中字段锁定：业务 update API 拦 check_status==1（TECH §5「审批中单据字段锁定」）
- due_at = now + sla_hours（默认 48h）；超时扫描随 I7 rules
- 全程留痕：approval_log 并入 sys_audit_log（category=APPROVAL）
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.log import get_logger
from infra.snowflake import new_id
from modules.approval.models import (
    ApprovalFlow,
    ApprovalFlowNode,
    ApprovalInstance,
    ApprovalTask,
)
from modules.identity.models import SysAuditLog

log = get_logger("approval")

BIZ_LABEL = {"contract": "合同", "receivables": "回款", "contract_void": "合同作废",
             # I7（PRD §5.6〔R26〕）：目标审核 / 绩效计划走统一审批引擎
             "target_review": "目标审核", "perf_plan": "绩效计划"}
DEFAULT_SLA_HOURS = 48


class ApprovalError(Exception):
    code = "APPROVAL.INVALID"

    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.errors = [msg]


class ApprovalStale(ApprovalError):
    code = "APPROVAL.STALE"  # CONTRACTS §3.10：审批时业务对象已被变更（base_version 不一致）


def _audit(session: AsyncSession, tenant_id: int, actor: tuple[int, str], action: str,
           instance_id: int, before: dict | None = None, after: dict | None = None) -> None:
    uid, uname = actor
    session.add(SysAuditLog(
        id=new_id(), tenant_id=tenant_id, category="APPROVAL", actor_type=1,
        actor_id=uid, actor_name=uname, action=action,
        target_type="approval_instance", target_id=str(instance_id),
        before=before, after=after,
    ))


async def ensure_default_flow(session: AsyncSession, tenant_id: int, biz_type: str) -> ApprovalFlow:
    """懒创建默认流程：单节点 dept_manager（v1 解析为租户管理员兜底；可视化设计器明确不做）。"""
    flow = (
        await session.execute(
            select(ApprovalFlow).where(ApprovalFlow.tenant_id == tenant_id,
                                       ApprovalFlow.biz_type == biz_type,
                                       ApprovalFlow.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if flow:
        return flow
    fid = new_id()
    flow = ApprovalFlow(id=fid, tenant_id=tenant_id, biz_type=biz_type,
                        name=f"{BIZ_LABEL.get(biz_type, biz_type)}审批（默认）", status=1)
    session.add(flow)
    await session.flush()
    session.add(ApprovalFlowNode(
        id=new_id(), tenant_id=tenant_id, flow_id=fid, seq=1,
        node_type="dept_manager", resolver={"org_up_level": 1}, condition={},
        approver_scope={}, sla_hours=DEFAULT_SLA_HOURS,
        gmt_create_time=datetime.now(UTC),
    ))
    await session.flush()
    return flow


NODE_TYPES = ("dept_manager", "users_or", "group_approval")
GROUP_ROLES = ("group_manager", "group_approver", "group_admin")
MATCH_SCOPES = ("managed", "all", "fixed")


async def _dept_leader(session: AsyncSession, tenant_id: int, submitter_id: int, up_levels) -> int | None:
    """提交人所在部门向上 up_levels 级的部门负责人（本租户在职成员，且不是提交人本人）。

    部门路径形如 /1/5/12（末段是部门自身）；负责人即提交人本人时继续向上逐级寻找（不 self-approve），
    到根仍没有则返回 None，由调用方兜底租户管理员。"""
    from sqlalchemy import text as sql_text

    path = (await session.execute(sql_text(
        "SELECT d.path FROM sys_membership m JOIN sys_dept d ON d.id = m.dept_id "
        "WHERE m.user_id = :u AND m.tenant_id = :t AND m.deleted_at IS NULL AND m.status = 1 "
        "AND d.deleted_at IS NULL ORDER BY m.id LIMIT 1"), {"u": submitter_id, "t": tenant_id})).scalar_one_or_none()
    segs = [x for x in (path or "").strip("/").split("/") if x.isdigit()]
    if not segs:
        return None
    try:
        lvl = max(1, int(up_levels or 1))
    except (TypeError, ValueError):
        lvl = 1
    for depth in range(max(0, len(segs) - lvl), -1, -1):  # 自目标层级起逐级向上
        leader = (await session.execute(sql_text(
            "SELECT d.leader_user_id FROM sys_dept d WHERE d.id = :d AND d.tenant_id = :t AND d.deleted_at IS NULL "
            "AND d.leader_user_id IS NOT NULL "
            "AND EXISTS (SELECT 1 FROM sys_membership m WHERE m.user_id = d.leader_user_id AND m.tenant_id = :t "
            "AND m.deleted_at IS NULL AND m.status = 1) "
            "AND EXISTS (SELECT 1 FROM sys_user u WHERE u.id = d.leader_user_id AND u.status = 0)"),
            {"d": int(segs[depth]), "t": tenant_id})).scalar_one_or_none()
        if leader is not None and int(leader) != submitter_id:
            return int(leader)
    return None


async def _resolve_approvers(session: AsyncSession, tenant_id: int, node: ApprovalFlowNode,
                             submitter_id: int) -> list[tuple[int, int | None]]:
    """解析节点审批人 → [(user_id, 审批人所属租户 id 或 None)]。

    - users_or（指定人，本租户在职成员，任一人可审）
    - dept_manager：提交人所在部门向上 N 级的负责人（见 _dept_leader）
    - group_approval（I7，PRD §5.4「集团审批组」）：解析源二选一之外跨租户到集团账户——
      按管辖范围匹配（默认）/ 集团角色全员 / 指定人员；经 SECURITY DEFINER 函数 fn_group_approvers 读取。
      任务行的 approver_tenant_id 记集团账户租户（TECH §5 approval_task.approver_tenant_id）
    解析失败兜底升级租户管理员（TECH §5）；空集=流程配置错误。

    此前只有 group_approval 一个分支：users_or / dept_manager 配置能保存、却一律落到租户管理员兜底——
    「指定人员」「部门负责人」两个节点类型从未按字面生效（编写 P62 审批组策略页时发现）。"""
    from sqlalchemy import text as sql_text

    resolver = node.resolver or {}
    if node.node_type == "users_or":
        ids = [int(u) for u in resolver.get("users") or []]
        if ids:
            rows = (await session.execute(sql_text(
                "SELECT DISTINCT u.id FROM sys_user u JOIN sys_membership m ON m.user_id = u.id "
                "AND m.tenant_id = :t AND m.deleted_at IS NULL AND m.status = 1 "
                "WHERE u.status = 0 AND u.id = ANY(:ids)"), {"t": tenant_id, "ids": ids})).scalars().all()
            if rows:
                return [(int(x), None) for x in rows]
    elif node.node_type == "dept_manager":
        leader = await _dept_leader(session, tenant_id, submitter_id, resolver.get("org_up_level") or 1)
        if leader is not None:
            return [(leader, None)]
    elif node.node_type == "group_approval":
        scope = resolver.get("match_scope") or "managed"
        found: list[tuple[int, int | None]] = []
        if scope == "fixed":
            ids = [int(u) for u in resolver.get("fixed_users") or []]
            if ids:
                gid = (await session.execute(sql_text(
                    "SELECT group_tenant_id FROM sys_tenant_relation WHERE biz_tenant_id = :t"), {"t": tenant_id})).scalar_one_or_none()
                found = [(u, int(gid) if gid else None) for u in ids]
        else:
            rows = (await session.execute(sql_text(
                "SELECT grp_id, usr_id FROM fn_group_approvers(:t, :role, :scope)"),
                {"t": tenant_id, "role": resolver.get("group_role") or "group_approver", "scope": scope})).all()
            found = [(int(r[1]), int(r[0])) for r in rows]
        if found:
            return found
        # 解析为空：升级节点——业务租户由租户管理员处理（TECH §5 兜底；集团账户管理员的「解析失败指派」随 I8）
    # 解析不到 / 兜底：取租户管理员
    rows = (
        await session.execute(sql_text(
            "SELECT DISTINCT u.id FROM sys_user u "
            "JOIN sys_membership m ON m.user_id = u.id AND m.tenant_id = :t AND m.deleted_at IS NULL AND m.status = 1 "
            "JOIN sys_membership_role mr ON mr.membership_id = m.id AND mr.deleted_at IS NULL "
            "JOIN sys_role r ON r.id = mr.role_id AND r.code = 'tenant_admin' "
            "WHERE u.status = 0"  # sys_user.status：0=正常（登录判定 status==0，TECH §3）
        ), {"t": tenant_id})
    ).scalars().all()
    admins = [int(x) for x in rows]
    if not admins:
        raise ApprovalError("审批人解析失败且租户无管理员（流程配置错误）")
    # 排除提交人本人（不 self-approve）；单管理员租户（管理员=提交人）回退允许自审——
    # 「确认人 ≠ 发起人」是 Plan/AI 卡的验收口径（ITERATIONS §8），审批动作由审批流自身留痕约束
    filtered = [u for u in admins if u != submitter_id]
    return [(u, None) for u in (filtered or admins)]


async def submit_approval(session: AsyncSession, *, tenant_id: int, biz_type: str, biz_id: int,
                          submitter: tuple[int, str], base_version: int | None = None) -> dict:
    """提交审批（同单据同时刻只允许一个进行中实例——TECH §5）。"""
    dup = (
        await session.execute(
            select(ApprovalInstance).where(
                ApprovalInstance.tenant_id == tenant_id, ApprovalInstance.biz_type == biz_type,
                ApprovalInstance.biz_id == biz_id, ApprovalInstance.status == 0,
                ApprovalInstance.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if dup:
        raise ApprovalError("该单据已有进行中的审批（同一时刻仅一个进行中实例）")
    flow = await ensure_default_flow(session, tenant_id, biz_type)
    nodes = (
        await session.execute(
            select(ApprovalFlowNode)
            .where(ApprovalFlowNode.tenant_id == tenant_id, ApprovalFlowNode.flow_id == flow.id)
            .order_by(ApprovalFlowNode.seq)
        )
    ).scalars().all()
    if not nodes:
        raise ApprovalError("流程无节点（配置错误）")
    first = nodes[0]
    approvers = await _resolve_approvers(session, tenant_id, first, submitter[0])
    iid = new_id()
    _audit(session, tenant_id, submitter, "approval.flow", iid,
           after={"nodes": [{"seq": n.seq, "node_type": n.node_type} for n in nodes]})
    inst = ApprovalInstance(
        id=iid, tenant_id=tenant_id, flow_id=flow.id, biz_type=biz_type, biz_id=biz_id,
        submitter_id=submitter[0], status=0, current_seq=1, base_version=base_version,
        creator_id=submitter[0], creator_name=submitter[1],
    )
    session.add(inst)
    await session.flush()
    sla = first.sla_hours or DEFAULT_SLA_HOURS
    for uid, approver_tenant in approvers:
        session.add(ApprovalTask(
            id=new_id(), tenant_id=tenant_id, instance_id=iid, node_id=first.id, seq=1,
            approver_user_id=uid, approver_tenant_id=approver_tenant, status=0,
            due_at=datetime.now(UTC) + timedelta(hours=sla),
            gmt_create_time=datetime.now(UTC),
        ))
    _audit(session, tenant_id, submitter, "approval.submit", iid,
           after={"biz_type": biz_type, "biz_id": str(biz_id), "approvers": [u for u, _t in approvers]})
    await session.flush()
    return {"instance_id": str(iid), "status": 0, "approvers": [u for u, _t in approvers]}


async def decide_approval(session: AsyncSession, tenant_id: int, instance_id: int,
                          approver: tuple[int, str], decision: str, comment: str | None,
                          on_done=None) -> dict:
    """同意/拒绝（拒绝必填理由）；最后一节点决定 → 回调 on_done(decided, instance) 落业务结果。"""
    inst = (
        await session.execute(
            select(ApprovalInstance).where(ApprovalInstance.id == instance_id,
                                           ApprovalInstance.tenant_id == tenant_id,
                                           ApprovalInstance.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if inst is None:
        raise ApprovalError("审批单不存在")
    if inst.status != 0:
        raise ApprovalError(f"审批单已处理（status={inst.status}）")
    task = (
        await session.execute(
            select(ApprovalTask).where(
                ApprovalTask.instance_id == instance_id, ApprovalTask.tenant_id == tenant_id,
                ApprovalTask.approver_user_id == approver[0], ApprovalTask.status == 0,
            )
        )
    ).scalar_one_or_none()
    if task is None:
        raise ApprovalError("你不在当前节点的审批人之列（无待办）")
    if decision == "reject" and not (comment or "").strip():
        raise ApprovalError("拒绝必须附理由（审批留痕）")
    task.status = 1 if decision == "approve" else 2
    task.comment = (comment or "")[:500] or None
    task.decided_at = datetime.now(UTC)
    if decision == "reject":
        inst.status = 2
        _audit(session, tenant_id, approver, "approval.reject", inst.id,
               before={"status": 0}, after={"status": 2, "comment": task.comment})
    else:
        # 或签（dept_manager/users_or/group_approval）：任一同意即当前节点通过。
        # 下一节点按「最新配置」在推进时解析并快照为任务行（TECH §5：未解析节点按最新配置解析）；
        # I7 前这里只查已存在的后续任务——而后续任务从未被创建，多节点流程实际只会走完第一节点。
        inst = (await session.execute(select(ApprovalInstance).where(
            ApprovalInstance.id == instance_id))).scalar_one()
        next_node = (await session.execute(
            select(ApprovalFlowNode).where(ApprovalFlowNode.flow_id == inst.flow_id,
                                           ApprovalFlowNode.seq > task.seq)
            .order_by(ApprovalFlowNode.seq).limit(1))).scalars().first()
        if next_node is None:
            inst.status = 1
            _audit(session, tenant_id, approver, "approval.approve", inst.id,
                   before={"status": 0}, after={"status": 1, "comment": task.comment})
        else:
            approvers = await _resolve_approvers(session, tenant_id, next_node, inst.submitter_id)
            sla = next_node.sla_hours or DEFAULT_SLA_HOURS
            for uid, approver_tenant in approvers:
                session.add(ApprovalTask(
                    id=new_id(), tenant_id=tenant_id, instance_id=inst.id, node_id=next_node.id,
                    seq=next_node.seq, approver_user_id=uid, approver_tenant_id=approver_tenant,
                    status=0, due_at=datetime.now(UTC) + timedelta(hours=sla),
                    gmt_create_time=datetime.now(UTC),
                ))
            inst.current_seq = next_node.seq
            _audit(session, tenant_id, approver, "approval.advance", inst.id,
                   before={"seq": task.seq},
                   after={"seq": next_node.seq, "node_type": next_node.node_type,
                          "approvers": [u for u, _t in approvers]})
    if on_done is not None and inst.status in (1, 2):
        await on_done(inst.status, inst)
    await session.flush()
    return {"instance_id": str(inst.id), "status": inst.status}


async def withdraw_approval(session: AsyncSession, tenant_id: int, instance_id: int,
                            submitter: tuple[int, str]) -> dict:
    """撤回（仅进行中 + 本人发起；首节点未处理前——v1 单节点即「无任何已处理 task」）。"""
    inst = (
        await session.execute(
            select(ApprovalInstance).where(ApprovalInstance.id == instance_id,
                                           ApprovalInstance.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if inst is None or inst.status != 0:
        raise ApprovalError("仅进行中的审批可撤回")
    if inst.submitter_id != submitter[0]:
        raise ApprovalError("仅发起人可撤回")
    decided = (
        await session.execute(
            select(ApprovalTask).where(
                ApprovalTask.instance_id == instance_id,
                ApprovalTask.status.in_((1, 2)),
            )
        )
    ).scalar_one_or_none()
    if decided is not None:
        raise ApprovalError("已有节点处理，不可撤回（可联系审批人拒绝）")
    inst.status = 3
    from sqlalchemy import update as sql_update

    await session.execute(
        sql_update(ApprovalTask).where(ApprovalTask.instance_id == instance_id, ApprovalTask.status == 0)
        .values(status=3, comment="发起人撤回", decided_at=datetime.now(UTC))
    )
    _audit(session, tenant_id, submitter, "approval.withdraw", inst.id,
           before={"status": 0}, after={"status": 3})
    await session.flush()
    return {"instance_id": str(inst.id), "status": 3}


# ── I7：流程配置（P62 审批组策略）与业务结果回调分派 ───────────────────────

CONFIGURABLE_BIZ = ("contract", "receivables", "target_review", "perf_plan", "contract_void")


async def configure_flow(session: AsyncSession, tenant_id: int, actor: tuple[int, str], biz_type: str,
                         nodes: list[dict]) -> dict:
    """租户管理员配置某单据类型的审批流（覆盖默认的单节点模板）。

    - 节点 1–5 个，顺序执行；node_type ∈ dept_manager / users_or / group_approval
    - group_approval 的解析策略（PRD §5.4）：match_scope=managed（按管辖范围匹配，默认）/ all（集团角色全员）/
      fixed（指定人员）；在途实例已解析的节点不变更，未解析的后续节点按新配置解析
    """
    if biz_type not in CONFIGURABLE_BIZ:
        raise ApprovalError(f"单据类型 {biz_type} 不支持配置审批流（{CONFIGURABLE_BIZ}）")
    if not 1 <= len(nodes) <= 5:
        raise ApprovalError("审批流须有 1–5 个节点")
    norm = []
    for i, n in enumerate(nodes, start=1):
        ntype = n.get("node_type")
        if ntype not in NODE_TYPES:
            raise ApprovalError(f"第 {i} 个节点的类型非法：{ntype}（{NODE_TYPES}）")
        resolver = dict(n.get("resolver") or {})
        if ntype == "group_approval":
            scope = resolver.get("match_scope") or "managed"
            if scope not in MATCH_SCOPES:
                raise ApprovalError(f"集团审批组解析策略非法：{scope}（{MATCH_SCOPES}）")
            role = resolver.get("group_role") or "group_approver"
            if role not in GROUP_ROLES:
                raise ApprovalError(f"集团角色非法：{role}（{GROUP_ROLES}）")
            if scope == "fixed" and not resolver.get("fixed_users"):
                raise ApprovalError("指定人员策略须给出 fixed_users")
            resolver = {"group_role": role, "match_scope": scope,
                        "fixed_users": [int(u) for u in resolver.get("fixed_users") or []]}
        elif ntype == "users_or":
            users = [int(u) for u in resolver.get("users") or []]
            if not users:
                raise ApprovalError("指定人或签节点须给出 users")
            resolver = {"users": users}
        else:  # dept_manager：保留配置的向上层级（此前一律改写成 1，且解析时并不按层级取负责人）
            try:
                lvl = int(resolver.get("org_up_level") or 1)
            except (TypeError, ValueError):
                raise ApprovalError("向上层级须为 1–10 的整数") from None
            if not 1 <= lvl <= 10:
                raise ApprovalError("向上层级须为 1–10 的整数")
            resolver = {"org_up_level": lvl}
        sla = n.get("sla_hours")
        if sla is not None and not 1 <= int(sla) <= 24 * 30:
            raise ApprovalError("节点 SLA 须在 1 小时–30 天之间")
        norm.append((i, ntype, resolver, int(sla) if sla is not None else DEFAULT_SLA_HOURS))

    flow = (await session.execute(select(ApprovalFlow).where(
        ApprovalFlow.tenant_id == tenant_id, ApprovalFlow.biz_type == biz_type,
        ApprovalFlow.deleted_at.is_(None)))).scalar_one_or_none()
    if flow is None:
        flow = ApprovalFlow(id=new_id(), tenant_id=tenant_id, biz_type=biz_type,
                            name=f"{BIZ_LABEL.get(biz_type, biz_type)}审批", status=1,
                            creator_id=actor[0], creator_name=actor[1])
        session.add(flow)
        await session.flush()
    # 旧节点只被「尚未解析到该节点」的在途实例按 seq 重新查找——直接替换即「后续节点按最新配置解析」；
    # 已生成的任务行不依赖节点行继续存在
    for old in (await session.execute(select(ApprovalFlowNode).where(
            ApprovalFlowNode.flow_id == flow.id))).scalars():
        await session.delete(old)
    await session.flush()
    for seq, ntype, resolver, sla in norm:
        session.add(ApprovalFlowNode(id=new_id(), tenant_id=tenant_id, flow_id=flow.id, seq=seq,
                                     node_type=ntype, resolver=resolver, condition={},
                                     approver_scope={}, sla_hours=sla, gmt_create_time=datetime.now(UTC)))
    flow.version = (flow.version or 0) + 1
    flow.modifier_id, flow.modifier_name = actor
    _audit(session, tenant_id, actor, "approval.flow.configure", flow.id,
           after={"biz_type": biz_type, "nodes": [{"seq": s, "node_type": t, "resolver": r}
                                                  for s, t, r, _sla in norm]})
    await session.flush()
    return {"flow_id": str(flow.id), "biz_type": biz_type, "version": flow.version,
            "nodes": [{"seq": s, "node_type": t, "resolver": r, "sla_hours": sla} for s, t, r, sla in norm]}


async def list_flows(session: AsyncSession, tenant_id: int) -> list[dict]:
    """本租户已配置的审批流（未配置的单据类型用默认单节点模板，不在列表内）。"""
    flows = (await session.execute(select(ApprovalFlow).where(
        ApprovalFlow.tenant_id == tenant_id, ApprovalFlow.deleted_at.is_(None)
    ).order_by(ApprovalFlow.biz_type))).scalars().all()
    out = []
    for f in flows:
        nodes = (await session.execute(select(ApprovalFlowNode).where(
                ApprovalFlowNode.flow_id == f.id).order_by(ApprovalFlowNode.seq))).scalars().all()
        out.append({"flow_id": str(f.id), "biz_type": f.biz_type,
                    "biz_label": BIZ_LABEL.get(f.biz_type, f.biz_type), "status": f.status,
                    "version": f.version,
                    "nodes": [{"seq": n.seq, "node_type": n.node_type, "resolver": n.resolver,
                               "sla_hours": n.sla_hours} for n in nodes]})
    return out


async def apply_biz_result(session: AsyncSession, tenant_id: int, inst, status: int) -> None:
    """审批终态 → 业务结果（合同生效 / 回款核销 / 目标生效）。租户内审批与集团审批共用同一分派。

    注意须导入 **service 模块**：`from modules import crm` 拿到的是包，包 __init__ 不导出任何服务函数——
    批 4a 抽出本函数时误写成经包访问，合同/回款审批「同意」即 500（I5 套件回归发现；目标审批分支写法正确故未暴露）。
    """
    from modules.crm import service as crm
    from modules.perf import service as perf

    if inst.biz_type == "contract":
        await crm.contract_approval_done(session, tenant_id, inst.biz_id, status)
    elif inst.biz_type == "receivables":
        await crm.receivables_approval_done(session, tenant_id, inst.biz_id, status)
    elif inst.biz_type == "target_review":
        await perf.approval_done(session, tenant_id, inst.biz_id, status == 1)
