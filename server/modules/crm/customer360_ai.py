"""客户 360 AI 画像（C-R07；设计 v2.2 §5.1 / §5.8——PG 投影 + 摘要 + 引用，落派生层）。

投影 = 服务层确定性聚合（既有 Customer360 页数据源同口径：客户/联系人/商机/合同/回款/
跟进活动；视图形态留 P2 登记）。摘要由 LLM 产出，**每条结论必须回指事实包字段**（引用闭合）；
落 ai_derived（kind=customer.profile.summary，可重算，AI 标识由前端组件渲染——C-R10）。
判断归模型、事实归代码〔§5.0〕：计数/金额合计为确定性查询，模型不产生任何数字。
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.llm_gateway import chat_completion
from infra.llm_json import parse_json_object

ROUTE_KEY = "*.evaluate"  # 快档
AGENT_ID = "a4_intel"
SKILL_ID = "customer360.profile"


async def build_factpack(session: AsyncSession, tenant_id: int, customer_id: int) -> dict:
    """确定性事实包（投影）：客户档案 + 各域聚合计数与金额合计（模型不产生任何数字）。"""
    row = (await session.execute(text(
        "SELECT c.id, c.customer_name, c.region, c.deal_status, u.realname AS owner_name "
        "FROM crm_customer c LEFT JOIN sys_user u ON u.id = c.owner_user_id "
        "WHERE c.tenant_id = :t AND c.id = :cid AND c.deleted_at IS NULL"),
        {"t": tenant_id, "cid": customer_id})).mappings().first()
    if row is None:
        return {}
    since = (datetime.now(UTC) - timedelta(days=90)).isoformat()
    agg = (await session.execute(text("""
        SELECT
          (SELECT count(*) FROM crm_contact WHERE tenant_id = :t AND customer_id = :cid AND deleted_at IS NULL) AS contacts,
          (SELECT count(*) FROM crm_opportunity WHERE tenant_id = :t AND customer_id = :cid AND deleted_at IS NULL) AS opps,
          (SELECT count(*) FROM crm_opportunity WHERE tenant_id = :t AND customer_id = :cid AND deleted_at IS NULL
             AND stage_code IN ('won','closed')) AS opps_won,
          (SELECT COALESCE(sum(money), 0) FROM crm_contract WHERE tenant_id = :t AND customer_id = :cid AND deleted_at IS NULL
             AND lifecycle_status IN (1,2,3)) AS contract_sum,
          (SELECT count(*) FROM crm_activity WHERE tenant_id = :t AND activity_type = 2 AND activity_type_id = :cid
             AND deleted_at IS NULL AND gmt_create_time >= :since) AS recent_activities,
          (SELECT max(gmt_create_time) FROM crm_activity WHERE tenant_id = :t AND activity_type = 2
             AND activity_type_id = :cid AND deleted_at IS NULL) AS last_activity_at
    """), {"t": tenant_id, "cid": customer_id, "since": since})).mappings().first()
    opp_stages = (await session.execute(text(
        "SELECT stage_code, count(*) AS n FROM crm_opportunity WHERE tenant_id = :t AND customer_id = :cid "
        "AND deleted_at IS NULL GROUP BY stage_code"),
        {"t": tenant_id, "cid": customer_id})).mappings().all()
    return {
        "customer": {"id": row["id"], "customer_name": row["customer_name"], "region": row["region"],
                     "deal_status": row["deal_status"], "owner_name": row["owner_name"]},
        "contacts": int(agg["contacts"] or 0),
        "opps": int(agg["opps"] or 0), "opps_won": int(agg["opps_won"] or 0),
        "opp_stages": {r["stage_code"]: int(r["n"]) for r in opp_stages},
        "contract_sum": float(agg["contract_sum"] or 0),
        "recent_activities_90d": int(agg["recent_activities"] or 0),
        "last_activity_at": str(agg["last_activity_at"]) if agg["last_activity_at"] else None,
    }


async def memory_notes(session, p, customer_id: int) -> list[dict]:
    """客户历史记忆（〔MM2〕多锚点预鉴权在 memory service 内 fail-closed；失败降级空列表）。

    B-W06 记忆消费面扩面（2026-11-28 核查补缺）：画像摘要消费记忆——软知识（历史沟通风格、
    合作注意事项）不进事实包（事实包 = 确定性聚合，数字以事实包为准），单独段落喂给模型并
    要求结论不据此改变事实引用。记忆不参与授权（〔MM10〕），预鉴权由 memory.service 承担。"""
    try:
        from modules.memory.service import search as mem_search

        # include_user=False：画像摘要会落 ai_derived 供其他成员查看，本人 user scope 记忆不得混入共享产物
        hits = await mem_search(session, p=p, anchors=[{"type": "customer", "id": str(customer_id)}],
                                query="合作历史 沟通注意 决策风格 风险提示", k=3, include_user=False)
        return [{"content": str(h.get("value_text") or "")[:200],
                 "memory_id": str(h.get("id") or "")} for h in (hits or [])[:3]]
    except Exception:
        return []


async def profile_summary(session: AsyncSession, tenant_id: int, customer_id: int,
                          factpack: dict, *, skill_body: str | None = None,
                          memories: list[dict] | None = None,
                          skill_version: str = "v1",
                          skill_data_class: int | None = None) -> dict:
    """画像摘要（LLM）：关系脉络/风险/下一步——结论回指事实包字段（引用闭合，不产数字）。

    memories（B-W06 扩面）：客户历史记忆作为软知识单独段落喂入——仅供脉络/风格参考，
    不得编造记忆外的数字；风险引用仍必须命中事实包字段。"""
    import json as _json

    system = skill_body or ("你是 B2B 销售的客户分析师。基于事实包输出客户画像，严格输出 JSON："
                            '{"summary": "≤150字画像", "risks": [{"point": "...", "evidence_key": "引用的事实包字段名"}], '
                            '"next_step": "建议"}。每个风险必须带 evidence_key（事实包字段名）；不得编造任何数字。')
    mem_block = (_json.dumps(memories, ensure_ascii=False) if memories else "（无）")
    user = (f"客户事实包（系统确定性聚合，数字以此为准）：\n{_json.dumps(factpack, ensure_ascii=False, default=str)}\n\n"
            f"客户历史记忆（软知识，仅供脉络参考；不得据此编造数字）：\n{mem_block}\n\n"
            "输出画像：summary（关系脉络与合作强度）、risks（1-3 条，每条带 evidence_key）、next_step。")
    result = await chat_completion(tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id=AGENT_ID,
                                   skill_version=skill_version, system=system, user_content=user,
                                   response_json=True, max_tokens=600, temperature=0.3,
                                   call_data_class=skill_data_class)
    parsed = parse_json_object(result.content)
    if parsed is None:
        raise ValueError("画像输出不是合法 JSON")
    fact_keys = set(factpack.keys()) | {"customer", "opps_won", "opp_stages", "contract_sum",
                                        "recent_activities_90d", "last_activity_at"}
    risks = []
    for r in (parsed.get("risks") or [])[:3]:
        if not isinstance(r, dict):
            continue
        ek = str(r.get("evidence_key") or "")
        risks.append({"point": str(r.get("point") or "")[:200],
                      "evidence_key": ek if ek in fact_keys else None})  # 引用必须命中事实包字段
    return {"summary": str(parsed.get("summary") or "")[:500], "risks": risks,
            "next_step": str(parsed.get("next_step") or "")[:300],
            "model": result.model, "usage": {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out}}


__all__ = ["build_factpack", "profile_summary", "memory_notes", "SKILL_ID", "AGENT_ID"]
