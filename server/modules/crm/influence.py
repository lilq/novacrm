"""联系人影响力/决策链（AI_INSIGHT_GOVERNANCE_DESIGN §4.8）。

v1 口径（确定性）：
- 互动：近 90 天 crm_activity 中 related_ids->>'contact_id' 命中该联系人；主联系人分享客户级活动；
- 决策角色：crm_contact.decision_role（1 决策/2 影响/3 使用/4 把关）；
- 商机参与：客户进行中商机数归一（联系人级关联表尚未建模，先作为客户级信号）；
- 最近度：最近一次互动/客户最近跟进；
- 层级：post 关键字（总经理/总监/经理/主管/工程师）。
LLM 只解释，不参与打分。
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.snowflake import new_id
from modules.crm.influence_models import CrmContactInfluence
from modules.insights.scoring import score_contact_influence

_ROLE_SCORE = {1: 1.0, 2: 0.75, 3: 0.5, 4: 0.6}
_SENIOR_KEYWORDS = (
    ("总经理", 1.0), ("副总", 0.9), ("总监", 0.85), ("经理", 0.7),
    ("主管", 0.6), ("主任", 0.75), ("工程师", 0.45), ("专员", 0.35),
)


def _seniority(post: str | None) -> float:
    text_value = str(post or "")
    for keyword, score in _SENIOR_KEYWORDS:
        if keyword in text_value:
            return score
    return 0.4


def _days(dt: datetime | None, now: datetime) -> float | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return max(0.0, (now - dt).total_seconds() / 86400.0)


async def build_influence(session: AsyncSession, tenant_id: int, customer_id: int,
                          now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    contacts = (await session.execute(text(
        "SELECT id, name, post, decision_role, is_primary FROM crm_contact "
        "WHERE tenant_id = :t AND customer_id = :c AND deleted_at IS NULL ORDER BY id"),
        {"t": tenant_id, "c": customer_id})).mappings().all()
    if not contacts:
        return {"contacts": [], "gaps": ["客户暂无联系人"], "version": "v1"}
    acts = (await session.execute(text(
        "SELECT related_ids->>'contact_id' AS contact_id, count(*) AS n, max(gmt_create_time) AS last_at "
        "FROM crm_activity WHERE tenant_id = :t AND activity_type = 2 AND activity_type_id = :c "
        "AND deleted_at IS NULL AND gmt_create_time >= now() - interval '90 days' "
        "GROUP BY related_ids->>'contact_id'"), {"t": tenant_id, "c": customer_id})).mappings().all()
    by_contact = {str(a["contact_id"]): a for a in acts if a["contact_id"]}
    customer_last = (await session.execute(text(
        "SELECT max(gmt_create_time) FROM crm_activity WHERE tenant_id = :t AND activity_type = 2 "
        "AND activity_type_id = :c AND deleted_at IS NULL"), {"t": tenant_id, "c": customer_id})).scalar()
    open_opps = int((await session.execute(text(
        "SELECT count(*) FROM crm_opportunity WHERE tenant_id = :t AND customer_id = :c "
        "AND deleted_at IS NULL AND (stage_code IS NULL OR stage_code NOT IN ('lost','closed'))"),
        {"t": tenant_id, "c": customer_id})).scalar() or 0)

    scored: list[dict] = []
    for c in contacts:
        cid = str(c["id"])
        act = by_contact.get(cid)
        contact_interactions = int(act["n"] or 0) if act else 0
        if c["is_primary"] and not act:
            # 主联系人分享客户级活动信号（联系人级关联尚未普及时避免全 0）
            customer_act = (await session.execute(text(
                "SELECT count(*) FROM crm_activity WHERE tenant_id = :t AND activity_type = 2 "
                "AND activity_type_id = :c AND deleted_at IS NULL "
                "AND gmt_create_time >= now() - interval '90 days'"),
                {"t": tenant_id, "c": customer_id})).scalar() or 0
            contact_interactions = int(customer_act)
        last_at = act["last_at"] if act else customer_last
        features = {
            "interaction": min(1.0, contact_interactions / 8.0),
            "decision_role": _ROLE_SCORE.get(c["decision_role"], 0.4),
            "opportunity_involvement": min(1.0, open_opps / 5.0),
            "recency": 1.0 - min(1.0, (_days(last_at, now) or 180.0) / 90.0),
            "seniority": _seniority(c["post"]),
            "days_since_touch": _days(last_at, now),
        }
        result = score_contact_influence(features, now=now)
        reasons = list(result["reasons"])
        if contact_interactions == 0:
            reasons.append("近 90 天无直接互动")
        if c["decision_role"] is None:
            reasons.append("未标注决策角色")
        else:
            reasons.append({1: "决策者", 2: "影响者", 3: "使用者", 4: "把关者"}.get(
                int(c["decision_role"]), "角色未知"))
        if c["is_primary"]:
            reasons.append("主联系人")
        if open_opps:
            reasons.append(f"参与 {open_opps} 个进行中商机")
        if last_at is not None:
            reasons.append(f"最近互动 {(_days(last_at, now) or 0):.0f} 天前")
        scored.append({
            "contact_id": int(c["id"]), "name": c["name"], "post": c["post"],
            "decision_role": c["decision_role"], "is_primary": bool(c["is_primary"]),
            "score": result["score"], "components": result["components"],
            "reasons": reasons, "version": result["version"],
        })
    total = sum(x["score"] for x in scored) or 1.0
    scored.sort(key=lambda x: -x["score"])
    for i, item in enumerate(scored, 1):
        item["rank"] = i
        item["share"] = round(item["score"] / total, 4)
    gaps: list[str] = []
    roles = {int(c["decision_role"]) for c in contacts if c["decision_role"] is not None}
    if 1 not in roles:
        gaps.append("未识别决策者")
    if 4 not in roles:
        gaps.append("未识别技术/合规把关者")
    if not any(c["is_primary"] for c in contacts):
        gaps.append("未设置主联系人")
    return {"contacts": scored, "gaps": gaps, "version": scored[0]["version"] if scored else "v1"}


async def persist_influence(session: AsyncSession, tenant_id: int, customer_id: int,
                            result: dict, actor: tuple[int, str]) -> int:
    """软删旧 active 行后写入新结果（保留历史，不物理删）。"""
    uid, uname = actor
    now = datetime.now(UTC)
    await session.execute(text(
        "UPDATE crm_contact_influence SET deleted_at = now(), modifier_id = :u, modifier_name = :n "
        "WHERE tenant_id = :t AND customer_id = :c AND deleted_at IS NULL"),
        {"t": tenant_id, "c": customer_id, "u": uid, "n": uname})
    count = 0
    for item in result.get("contacts") or []:
        session.add(CrmContactInfluence(
            id=new_id(), tenant_id=tenant_id, customer_id=customer_id,
            contact_id=int(item["contact_id"]), score=float(item["score"]),
            components=item["components"], reasons=item["reasons"],
            rank=int(item["rank"]), share=float(item["share"]),
            computed_at=now, rank_version=str(item.get("version") or "v1"),
            creator_id=uid, creator_name=uname,
        ))
        count += 1
    await session.flush()
    return count


__all__ = ["build_influence", "persist_influence"]
