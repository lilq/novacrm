"""D-05 补全项（审批流 NL 草案 / 考核评语 / 客户分群 / 归因聚合 / 集团材料摘要卡）。

统一模式（与 customer360_ai 同构）：事实包/统计由代码确定性产出〔§5.0 规则守不变式〕，
LLM 只做草案生成与解读；产出落 ai_derived（组装层写）+ 返回值——写操作一律走
既有 Plan/REST 由人确认（审批流配置 = config.write CW；考核评语 = 人确认后保存）。
客户分群评分是规则打分（不让 LLM 直接给分数——设计 §5.8 明令）。
本模块不 import ai/（skill body 由组装层注入，LLM 走 infra 网关）。
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.context_assembler import CacError, CacItem, assemble
from infra.llm_json import parse_json_object
from infra.model_call import call_model

ROUTE_KEY = "*.evaluate"
INSIGHT_CAC_BUDGET_TOKENS = 24000


async def _cac_mode(tenant_id: int) -> str:
    """CC4：`ff_cac_assembler` 三态；读取失败按 off（旧行为）。"""
    try:
        from modules.identity.service import is_flag_value

        raw = await is_flag_value(tenant_id, "ff_cac_assembler")
    except Exception:  # noqa: BLE001
        return "off"
    if raw is True:
        return "on"
    text = str(raw).strip().lower() if raw is not None else ""
    return text if text in ("on", "shadow", "off") else "off"


async def _llm(tenant_id: int, skill_id: str, body: str | None, user: str, *, max_tokens: int = 600,
               agent_id: str, skill_version: str = "v1",
               call_data_class: int | None = None) -> dict:
    system = body or "你是 NovaCRM 的业务解读助手：只输出 JSON，不编造事实包外的数字与内容。"
    if await _cac_mode(tenant_id) == "on":
        try:
            system = assemble(
                [CacItem("Z1", f"skill.{skill_id}", system, provenance="platform", data_class=1)],
                skill_id=skill_id, budget_tokens=INSIGHT_CAC_BUDGET_TOKENS).system
        except CacError:
            pass  # 技能正文超稳定段预算：回退 legacy（可用性优先）
    result = await call_model(tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id=agent_id,
                                   skill_version=skill_version, system=system, user_content=user,
                                   response_json=True, max_tokens=max_tokens, temperature=0.3,
                                   call_data_class=call_data_class)
    parsed = parse_json_object(result.content)
    if parsed is None:
        raise ValueError("输出不是合法 JSON")
    return {"data": parsed, "model": result.model,
            "usage": {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out}}


# ── 1) 审批流自然语言配置草案（人确认后走 PUT /approvals/flows/{biz_type} 生效）──

async def approval_flow_factpack(session: AsyncSession, tenant_id: int, biz_type: str) -> dict:
    # 真实表结构：approval_flow_node(node_type/resolver/approver_scope/seq)——此前查不存在的
    # node_name/approver_type，接口 500（2026-12-05 实跑发现）。
    rows = (await session.execute(text(
        "SELECT f.name, f.biz_type, n.node_type, n.resolver, n.approver_scope, n.seq "
        "FROM approval_flow f LEFT JOIN approval_flow_node n ON n.flow_id = f.id "
        "WHERE f.tenant_id = :t AND f.deleted_at IS NULL AND f.biz_type = :b "
        "ORDER BY f.id, n.seq LIMIT 20"),
        {"t": tenant_id, "b": biz_type})).mappings().all()
    existing = []
    for r in rows:
        if not existing or existing[-1]["name"] != r["name"]:
            existing.append({"name": r["name"], "nodes": []})
        if r["node_type"]:
            existing[-1]["nodes"].append({"node": r["node_type"], "resolver": r["resolver"],
                                          "approver_scope": r["approver_scope"], "seq": r["seq"]})
    return {"biz_type": biz_type, "existing_flows": existing}


def _validate_flow_draft(draft: dict) -> list[str]:
    """草案结构校验（确定性）：节点 ≥1、每节点有审批人类型与名称、无环引用描述。"""
    problems = []
    nodes = draft.get("nodes") or []
    if not nodes:
        problems.append("草案无节点")
    for i, n in enumerate(nodes, 1):
        if not str(n.get("approver") or "").strip():
            problems.append(f"节点{i} 缺审批人")
        if not str(n.get("name") or "").strip():
            problems.append(f"节点{i} 缺节点名")
    return problems


async def approval_flow_draft(session: AsyncSession, tenant_id: int, biz_type: str, request_nl: str,
                              *, skill_body: str | None = None,
                              skill_version: str = "v1",
                              skill_data_class: int | None = None) -> dict:
    fp = await approval_flow_factpack(session, tenant_id, biz_type)
    import json as _json

    out = await _llm(tenant_id, "approval.flow_draft", skill_body,
                     f"现有审批流结构（同单据类型，供参考风格）：\n{_json.dumps(fp, ensure_ascii=False)}\n\n"
                     f"配置诉求（自然语言）：{request_nl}\n\n"
                     '生成审批流配置草案，严格输出 JSON：{"flow_name": "流名", "nodes": [{"name": "节点名", '
                     '"approver": "审批人（角色或指定）", "condition": "条件（无条件则空）"}], '
                     '"notes": ["说明"]}',
                     max_tokens=700, agent_id="a6_approval", skill_version=skill_version,
                     call_data_class=skill_data_class)
    draft = out["data"]
    problems = _validate_flow_draft(draft)
    return {"draft": draft, "problems": problems,  # 校验问题清单——人确认界面展示
            "factpack": fp, "model": out["model"], "usage": out["usage"],
            "note": "配置草案——生效前须过校验并由管理员确认（config.write Plan/既有 PUT 接口）"}


# ── 2) 考核评语草稿（rate 由 perf 模块算好照录；正式评语人确认后保存）──

async def perf_comment(session: AsyncSession, tenant_id: int, member_name: str, *,
                       skill_body: str | None = None, skill_version: str = "v1",
                       skill_data_class: int | None = None) -> dict:
    """考核评语：按真实表结构取「成员最新考核期评分 + 个人目标」。

    perf_assessment 只有用户/周期的 self_total/manager_total（没有逐目标 actual），
    perf_target 提供个人目标（owner_type=5）。此前误查不存在的 pa.target_id → 接口 500；
    现在只喂真实存在的字段，完成值缺失时明确写「素材缺失」，不让模型编造完成率。
    """
    row = (await session.execute(text(
        "SELECT u.id AS user_id FROM sys_user u JOIN sys_membership m ON m.user_id = u.id "
        "WHERE m.tenant_id = :t AND m.deleted_at IS NULL AND u.realname = :n LIMIT 1"),
        {"t": tenant_id, "n": member_name})).mappings().first()
    if row is None:
        return {"member": member_name, "items": [],
                "draft": {"comment": "未找到该成员的考核记录，请人工填写。", "highlights": [], "gaps": []},
                "model": None, "usage": {"tokens_in": 0, "tokens_out": 0},
                "note": "确定性兜底（成员不存在）——未调用模型"}
    user_id = int(row["user_id"])
    assess = (await session.execute(text(
        "SELECT period, self_total, manager_total, status, comment FROM perf_assessment "
        "WHERE tenant_id = :t AND user_id = :u AND deleted_at IS NULL "
        "ORDER BY period DESC LIMIT 1"),
        {"t": tenant_id, "u": user_id})).mappings().first()
    if assess is None:
        return {"member": member_name, "items": [],
                "draft": {"comment": "该成员暂无考核评分记录，请人工填写。", "highlights": [], "gaps": []},
                "model": None, "usage": {"tokens_in": 0, "tokens_out": 0},
                "note": "确定性兜底（无考核记录）——未调用模型"}
    targets = (await session.execute(text(
        "SELECT dimension, amount, status FROM perf_target "
        "WHERE tenant_id = :t AND owner_type = 5 AND owner_id = :u AND period = :p "
        "AND deleted_at IS NULL ORDER BY dimension"),
        {"t": tenant_id, "u": user_id, "p": assess["period"]})).mappings().all()
    items = [{"item": "自评总分", "value": float(assess["self_total"] or 0)},
             {"item": "经理评分", "value": float(assess["manager_total"] or 0)},
             {"item": "考核状态", "value": int(assess["status"] or 0)}]
    items += [{"item": f"目标：{DIMENSION_LABELS.get(int(r['dimension']), r['dimension'])}",
               "target": float(r["amount"] or 0), "target_status": int(r["status"] or 0)}
              for r in targets]
    import json as _json

    out = await _llm(tenant_id, "perf.comment_draft", skill_body,
                     f"成员：{member_name}（考核期 {assess['period']}）\n"
                     f"评分与目标事实（只有这些；没有完成值，不得编造完成率）：\n"
                     f"{_json.dumps(items, ensure_ascii=False)}\n"
                     f"已有评语：{assess['comment'] or '（无）'}\n\n"
                     '生成考核评语草稿，严格输出 JSON：{"comment": "≤150字 评语（对事不对人：达成亮点+'
                     '差距项+下期改进建议）", "highlights": ["达成项"], "gaps": ["差距项"]}',
                     max_tokens=500, agent_id="a8_coach", skill_version=skill_version,
                     call_data_class=skill_data_class)
    return {"member": member_name, "items": items, "period": assess["period"], "draft": out["data"],
            "model": out["model"], "usage": out["usage"],
            "note": "评语草稿——正式评语由经理确认后保存（人确认）"}


# ── 3) 客户分群/流失（分层规则打分由代码做——LLM 只解释不让 LLM 给分数）──

DIMENSION_LABELS = {1: "合同额", 2: "回款额", 3: "新增立项数"}
SEGMENT_RULES = ("流失风险：近90天无跟进且名下有进行中商机；高价值A：合同额合计居前25%或赢单≥3；"
                 "成长期B：有效商机≥2；其他→维持C")


async def customer_segments(session: AsyncSession, tenant_id: int, *,
                            skill_body: str | None = None, skill_version: str = "v1",
                            skill_data_class: int | None = None) -> dict:
    rows = (await session.execute(text(
        "SELECT c.id, c.customer_name, "
        "  (SELECT count(*) FROM crm_opportunity o WHERE o.customer_id = c.id AND o.deleted_at IS NULL "
        "     AND o.stage_code NOT IN ('lost','closed')) AS open_opps, "
        "  (SELECT count(*) FROM crm_opportunity o WHERE o.customer_id = c.id AND o.deleted_at IS NULL "
        "     AND o.stage_code = 'won') AS opps_won, "
        "  (SELECT COALESCE(sum(ct.money), 0) FROM crm_contract ct WHERE ct.customer_id = c.id "
        "     AND ct.deleted_at IS NULL AND ct.lifecycle_status IN (1,2,3)) AS contract_sum, "
        "  (SELECT max(a.gmt_create_time) FROM crm_activity a WHERE a.activity_type = 2 "
        "     AND a.activity_type_id = c.id AND a.deleted_at IS NULL) AS last_touch "
        "FROM crm_customer c WHERE c.tenant_id = :t AND c.deleted_at IS NULL LIMIT 100"),
        {"t": tenant_id})).mappings().all()
    sums = sorted((float(r["contract_sum"] or 0) for r in rows), reverse=True)
    p75 = sums[int(len(sums) * 0.25)] if sums else 0.0  # 前 25% 分位（代码算）
    groups: dict[str, list] = {"流失风险": [], "高价值A": [], "成长期B": [], "维持C": []}
    for r in rows:
        stale_days = ((datetime.now(UTC) - r["last_touch"]).days if r["last_touch"] else 999)
        name = r["customer_name"]
        # 口径与 SEGMENT_RULES / 设计 §5.8 一致：近 90 天无跟进才判流失风险
        #（此前代码写 60 天，规则文案与实现不一致，同一客户会提前 30 天被标红）
        if stale_days > 90 and int(r["open_opps"] or 0) > 0:
            seg = "流失风险"
        elif float(r["contract_sum"] or 0) >= p75 and p75 > 0 or int(r["opps_won"] or 0) >= 3:
            seg = "高价值A"
        elif int(r["open_opps"] or 0) >= 2:
            seg = "成长期B"
        else:
            seg = "维持C"
        groups[seg].append(name)
    summary = {k: {"count": len(v), "samples": v[:5]} for k, v in groups.items()}
    import json as _json

    out = await _llm(tenant_id, "customer.segment", skill_body,
                     f"客户分层结果（规则打分由系统完成——{SEGMENT_RULES}；你不评分只解释）：\n"
                     f"{_json.dumps(summary, ensure_ascii=False)}\n\n"
                     '生成分群解读，严格输出 JSON：{"conclusion": "≤150字 分群概览与经营含义", '
                     '"reason": "分层规则引用", "next_step": "各层处置建议"}',
                     max_tokens=500, agent_id="a4_intel", skill_version=skill_version,
                     call_data_class=skill_data_class)
    return {"segments": summary, "interpretation": out["data"], "model": out["model"],
            "usage": out["usage"], "note": "分层评分由规则计算——LLM 不给分数（设计 §5.8）"}


# ── 4) 归因聚合（同类项目赢输聚合——统计由代码，归因解读归 LLM）──

async def win_loss_attribution(session: AsyncSession, tenant_id: int, *,
                                skill_body: str | None = None, skill_version: str = "v1",
                                skill_data_class: int | None = None) -> dict:
    # 报告表没有 close_reason_code（此前查询不存在列 → 500）；失单原因以商机关闭原因为准。
    stats = (await session.execute(text(
        "SELECT r.type, count(*) AS n FROM crm_win_loss_report r "
        "WHERE r.tenant_id = :t AND r.deleted_at IS NULL GROUP BY r.type ORDER BY r.type"),
        {"t": tenant_id})).mappings().all()
    top = (await session.execute(text(
        "SELECT close_reason_code, count(*) AS n FROM crm_opportunity "
        "WHERE tenant_id = :t AND deleted_at IS NULL AND close_reason_code IS NOT NULL "
        "GROUP BY close_reason_code ORDER BY count(*) DESC LIMIT 1"),
        {"t": tenant_id})).mappings().first()
    agg = {("won" if r["type"] == 1 else "lost"): int(r["n"] or 0) for r in stats}
    factpack = {"won_reports": agg.get("won", 0), "lost_reports": agg.get("lost", 0),
                "top_close_reason_code": top["close_reason_code"] if top else None,
                "top_close_reason_count": int(top["n"] or 0) if top else 0,
                "note": "报告份数聚合由系统统计"}
    import json as _json

    out = await _llm(tenant_id, "report.attribution", skill_body,
                     f"赢输报告聚合（系统统计）：\n{_json.dumps(factpack, ensure_ascii=False)}\n\n"
                     '生成同类项目归因解读，严格输出 JSON：{"conclusion": "≤150字 赢输归因概览", '
                     '"reason": "引用统计数字", "patterns": ["常见输因模式"], "next_step": "赢单经验固化建议"}',
                     max_tokens=500, agent_id="a7_analyst", skill_version=skill_version,
                     call_data_class=skill_data_class)
    return {"factpack": factpack, "interpretation": out["data"], "model": out["model"],
            "usage": out["usage"]}


# ── 5) 集团材料摘要卡（集团审批/撞单——只读脱敏聚合，决定仍是人〔R8〕）──

async def group_material_brief(session: AsyncSession, group_tenant_id: int, *,
                               skill_body: str | None = None, skill_version: str = "v1",
                               skill_data_class: int | None = None) -> dict:
    # approval_task 是无 AuditMixin 的轻量表（无 deleted_at 列）——此前查询该列会 500。
    rows = (await session.execute(text(
        "SELECT i.biz_type, count(*) AS n, min(t.gmt_create_time) AS oldest "
        "FROM approval_task t JOIN approval_instance i ON i.id = t.instance_id "
        "WHERE t.tenant_id = :t AND t.status = 0 GROUP BY i.biz_type"),
        {"t": group_tenant_id})).mappings().all()
    items = [{"biz_type": r["biz_type"], "pending": int(r["n"] or 0),
              "oldest_days": ((datetime.now(UTC) - r["oldest"]).days if r["oldest"] else 0)} for r in rows]
    import json as _json

    out = await _llm(group_tenant_id, "group.material_brief", skill_body,
                     f"集团待办材料聚合（脱敏——只有类型/数量/滞留天数，不含明细与租户名）：\n"
                     f"{_json.dumps(items, ensure_ascii=False)}\n\n"
                     '生成摘要卡，严格输出 JSON：{"conclusion": "≤120字 集团待办摘要", '
                     '"reason": "滞留与分布引用", "next_step": "优先处理建议"}',
                     max_tokens=400, agent_id="a7_analyst", skill_version=skill_version,
                     call_data_class=skill_data_class)
    return {"items": items, "brief": out["data"], "model": out["model"], "usage": out["usage"],
            "note": "脱敏聚合——仲裁/审批决定仍由人（永不授予 AI）"}


__all__ = ["approval_flow_draft", "perf_comment", "customer_segments", "win_loss_attribution",
           "group_material_brief", "_validate_flow_draft"]
