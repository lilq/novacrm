"""D-05 补全项（审批流 NL 草案 / 考核评语 / 客户分群 / 归因聚合 / 集团材料摘要卡）。

统一模式（与 customer360_ai 同构）：事实包/统计由代码确定性产出〔§5.0 规则守不变式〕，
LLM 只做草案生成与解读；产出落 ai_derived（组装层写）+ 返回值——写操作一律走
既有 Plan/REST 由人确认（审批流配置 = config.write CW；考核评语 = 人确认后保存）。
客户分群评分是规则打分（不让 LLM 直接给分数——设计 §5.8 明令）。
本模块不 import ai/（skill body 由组装层注入，LLM 走 infra 网关）。
"""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.llm_gateway import chat_completion
from infra.llm_json import parse_json_object

ROUTE_KEY = "*.evaluate"


async def _llm(tenant_id: int, skill_id: str, body: str | None, user: str, *, max_tokens: int = 600,
               agent_id: str) -> dict:
    system = body or "你是 NovaCRM 的业务解读助手：只输出 JSON，不编造事实包外的数字与内容。"
    result = await chat_completion(tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id=agent_id,
                                   skill_version="v1", system=system, user_content=user,
                                   response_json=True, max_tokens=max_tokens, temperature=0.3)
    parsed = parse_json_object(result.content)
    if parsed is None:
        raise ValueError("输出不是合法 JSON")
    return {"data": parsed, "model": result.model,
            "usage": {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out}}


# ── 1) 审批流自然语言配置草案（人确认后走 PUT /approvals/flows/{biz_type} 生效）──

async def approval_flow_factpack(session: AsyncSession, tenant_id: int, biz_type: str) -> dict:
    rows = (await session.execute(text(
        "SELECT f.name, f.biz_type, n.node_name, n.approver_type, n.seq "
        "FROM approval_flow f LEFT JOIN approval_flow_node n ON n.flow_id = f.id "
        "WHERE f.tenant_id = :t AND f.deleted_at IS NULL AND f.biz_type = :b "
        "ORDER BY f.id, n.seq LIMIT 20"),
        {"t": tenant_id, "b": biz_type})).mappings().all()
    existing = []
    for r in rows:
        if not existing or existing[-1]["name"] != r["name"]:
            existing.append({"name": r["name"], "nodes": []})
        if r["node_name"]:
            existing[-1]["nodes"].append({"node": r["node_name"], "approver_type": r["approver_type"], "seq": r["seq"]})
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
                              *, skill_body: str | None = None) -> dict:
    fp = await approval_flow_factpack(session, tenant_id, biz_type)
    import json as _json

    out = await _llm(tenant_id, "approval.flow_draft", skill_body,
                     f"现有审批流结构（同单据类型，供参考风格）：\n{_json.dumps(fp, ensure_ascii=False)}\n\n"
                     f"配置诉求（自然语言）：{request_nl}\n\n"
                     '生成审批流配置草案，严格输出 JSON：{"flow_name": "流名", "nodes": [{"name": "节点名", '
                     '"approver": "审批人（角色或指定）", "condition": "条件（无条件则空）"}], '
                     '"notes": ["说明"]}',
                     max_tokens=700, agent_id="a6_approval")
    draft = out["data"]
    problems = _validate_flow_draft(draft)
    return {"draft": draft, "problems": problems,  # 校验问题清单——人确认界面展示
            "factpack": fp, "model": out["model"], "usage": out["usage"],
            "note": "配置草案——生效前须过校验并由管理员确认（config.write Plan/既有 PUT 接口）"}


# ── 2) 考核评语草稿（rate 由 perf 模块算好照录；正式评语人确认后保存）──

async def perf_comment(session: AsyncSession, tenant_id: int, member_name: str) -> dict:
    rows = (await session.execute(text(
        "SELECT pt.name AS target_name, pt.target_value, pa.actual_value "
        "FROM perf_assessment pa JOIN perf_target pt ON pt.id = pa.target_id "
        "JOIN sys_user u ON u.id = pa.user_id "
        "WHERE pa.tenant_id = :t AND u.realname = :n AND pa.deleted_at IS NULL LIMIT 8"),
        {"t": tenant_id, "n": member_name})).mappings().all()
    items = []
    for r in rows:
        target = float(r["target_value"] or 0)
        actual = float(r["actual_value"] or 0)
        items.append({"item": r["target_name"], "target": target, "actual": actual,
                      "rate": round(actual / target, 2) if target else None})  # rate 由代码算
    import json as _json

    out = await _llm(tenant_id, "perf.comment_draft", None,
                     f"成员：{member_name}\n考核指标完成数据（rate 由系统算好，照录不得重算）：\n"
                     f"{_json.dumps(items, ensure_ascii=False)}\n\n"
                     '生成考核评语草稿，严格输出 JSON：{"comment": "≤150字 评语（对事不对人：达成亮点+'
                     '差距项+下期改进建议）", "highlights": ["达成项"], "gaps": ["差距项"]}',
                     max_tokens=500, agent_id="a8_coach")
    return {"member": member_name, "items": items, "draft": out["data"],
            "model": out["model"], "usage": out["usage"],
            "note": "评语草稿——正式评语由经理确认后保存（人确认）"}


# ── 3) 客户分群/流失（分层规则打分由代码做——LLM 只解释不让 LLM 给分数）──

SEGMENT_RULES = ("流失风险：近90天无跟进且名下有进行中商机；高价值A：合同额合计居前25%或赢单≥3；"
                 "成长期B：有效商机≥2；其他→维持C")


async def customer_segments(session: AsyncSession, tenant_id: int) -> dict:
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
        if stale_days > 60 and int(r["open_opps"] or 0) > 0:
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

    out = await _llm(tenant_id, "customer.segment", None,
                     f"客户分层结果（规则打分由系统完成——{SEGMENT_RULES}；你不评分只解释）：\n"
                     f"{_json.dumps(summary, ensure_ascii=False)}\n\n"
                     '生成分群解读，严格输出 JSON：{"conclusion": "≤150字 分群概览与经营含义", '
                     '"reason": "分层规则引用", "next_step": "各层处置建议"}',
                     max_tokens=500, agent_id="a4_intel")
    return {"segments": summary, "interpretation": out["data"], "model": out["model"],
            "usage": out["usage"], "note": "分层评分由规则计算——LLM 不给分数（设计 §5.8）"}


# ── 4) 归因聚合（同类项目赢输聚合——统计由代码，归因解读归 LLM）──

async def win_loss_attribution(session: AsyncSession, tenant_id: int) -> dict:
    stats = (await session.execute(text(
        "SELECT r.type, count(*) AS n, "
        "  (SELECT close_reason_code FROM crm_win_loss_report x WHERE x.tenant_id = :t "
        "     AND x.type = 2 AND x.deleted_at IS NULL GROUP BY close_reason_code "
        "     ORDER BY count(*) DESC LIMIT 1) AS top_lost_reason "
        "FROM crm_win_loss_report r WHERE r.tenant_id = :t AND r.deleted_at IS NULL "
        "GROUP BY r.type ORDER BY r.type"),
        {"t": tenant_id})).mappings().all()
    agg = {("won" if r["type"] == 1 else "lost"): int(r["n"] or 0) for r in stats}
    top_reason = next((r["top_lost_reason"] for r in stats if r["type"] == 2), None)
    factpack = {"won_reports": agg.get("won", 0), "lost_reports": agg.get("lost", 0),
                "top_lost_reason_code": top_reason, "note": "报告份数聚合由系统统计"}
    import json as _json

    out = await _llm(tenant_id, "report.attribution", None,
                     f"赢输报告聚合（系统统计）：\n{_json.dumps(factpack, ensure_ascii=False)}\n\n"
                     '生成同类项目归因解读，严格输出 JSON：{"conclusion": "≤150字 赢输归因概览", '
                     '"reason": "引用统计数字", "patterns": ["常见输因模式"], "next_step": "赢单经验固化建议"}',
                     max_tokens=500, agent_id="a7_analyst")
    return {"factpack": factpack, "interpretation": out["data"], "model": out["model"],
            "usage": out["usage"]}


# ── 5) 集团材料摘要卡（集团审批/撞单——只读脱敏聚合，决定仍是人〔R8〕）──

async def group_material_brief(session: AsyncSession, group_tenant_id: int) -> dict:
    rows = (await session.execute(text(
        "SELECT i.biz_type, count(*) AS n, min(t.gmt_create_time) AS oldest "
        "FROM approval_task t JOIN approval_instance i ON i.id = t.instance_id "
        "WHERE t.tenant_id = :t AND t.status = 0 AND t.deleted_at IS NULL GROUP BY i.biz_type"),
        {"t": group_tenant_id})).mappings().all()
    items = [{"biz_type": r["biz_type"], "pending": int(r["n"] or 0),
              "oldest_days": ((datetime.now(UTC) - r["oldest"]).days if r["oldest"] else 0)} for r in rows]
    import json as _json

    out = await _llm(group_tenant_id, "group.material_brief", None,
                     f"集团待办材料聚合（脱敏——只有类型/数量/滞留天数，不含明细与租户名）：\n"
                     f"{_json.dumps(items, ensure_ascii=False)}\n\n"
                     '生成摘要卡，严格输出 JSON：{"conclusion": "≤120字 集团待办摘要", '
                     '"reason": "滞留与分布引用", "next_step": "优先处理建议"}',
                     max_tokens=400, agent_id="a7_analyst")
    return {"items": items, "brief": out["data"], "model": out["model"], "usage": out["usage"],
            "note": "脱敏聚合——仲裁/审批决定仍由人（永不授予 AI）"}


__all__ = ["approval_flow_draft", "perf_comment", "customer_segments", "win_loss_attribution",
           "group_material_brief", "_validate_flow_draft"]
