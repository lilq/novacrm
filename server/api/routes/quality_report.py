"""AI 质量承诺报告与平台运营视图（D-07；P46——AI_EVAL §7.8 口径）。

对租户只出**脱敏聚合**（采纳率/撤销率/可用性/派生层覆盖）——不暴露 judge 分、用例内容、
trace 明细（AI_EVAL §7.8 / PRD P46）。平台运营视图（平台管理员）追加跨租户聚合与
治理指标（同样是聚合值）——指标真实可查（从 ai_feedback/agent_runs/llm_calls 等事实表聚合）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text as _t
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import provide_session
from modules.identity.models import SysMembershipRole, SysRole
from modules.identity.service import PrincipalContext

from ..deps import require_principal
from sqlalchemy import select as _select

router = APIRouter(prefix="/ai/quality", tags=["quality-report"])


async def _is_platform_admin(session: AsyncSession, principal: PrincipalContext) -> bool:
    roles = (await session.execute(
        _select(SysRole.code).join(SysMembershipRole, SysMembershipRole.role_id == SysRole.id)
        .where(SysMembershipRole.membership_id == principal.membership_id))).scalars().all()
    return "platform_admin" in roles or "*" in roles


@router.get("/report")
async def quality_report(session: AsyncSession = Depends(provide_session),
                         principal: PrincipalContext = Depends(require_principal)):
    """P46 AI 质量承诺（租户视角，脱敏聚合——AI_EVAL §7.8：不暴露 judge 分/用例/trace）。"""
    t = principal.tenant_id
    fb = (await session.execute(_t(
        "SELECT count(*) AS total, "
        "count(*) FILTER (WHERE rating = 'thumb_up') AS up, "
        "count(*) FILTER (WHERE rating = 'thumb_down') AS down "
        "FROM ai_feedback WHERE tenant_id = :t AND deleted_at IS NULL"), {"t": t})).mappings().first()
    runs = (await session.execute(_t(
        "SELECT count(*) AS total, "
        "count(*) FILTER (WHERE status = 1) AS ok, "
        "count(*) FILTER (WHERE status = 2) AS failed, "
        "count(*) FILTER (WHERE degraded) AS degraded, "
        "COALESCE(avg(first_token_ms) FILTER (WHERE first_token_ms IS NOT NULL), 0) AS avg_first_ms, "
        "COALESCE(sum(cost), 0) AS cost_sum "
        "FROM agent_runs WHERE tenant_id = :t AND deleted_at IS NULL "
        "AND gmt_create_time >= now() - interval '30 days'"), {"t": t})).mappings().first()
    plans = (await session.execute(_t(
        "SELECT count(*) FILTER (WHERE status IN ('executed','auto_applied')) AS applied, "
        "count(*) FILTER (WHERE status = 'cancelled') AS undone "
        "FROM ai_plan WHERE tenant_id = :t AND deleted_at IS NULL"), {"t": t})).mappings().first()
    derived = (await session.execute(_t(
        "SELECT count(DISTINCT kind) AS kinds, count(*) AS total "
        "FROM ai_derived WHERE tenant_id = :t AND deleted_at IS NULL"), {"t": t})).scalar()
    applied_n = int(plans["applied"] or 0)
    undone_n = int(plans["undone"] or 0)
    total_n = int(runs["total"] or 0)
    ok_n = int(runs["ok"] or 0)
    fb_total = int(fb["total"] or 0)

    def _rate(a: int, b: int) -> float | None:
        return round(a / b, 3) if b else None

    return {"code": "OK", "data": {
        "period": "近30天",
        "availability": {"run_total": total_n, "ok_rate": _rate(ok_n, total_n),
                         "degraded_rate": _rate(int(runs["degraded"] or 0), total_n)},
        "first_token_avg_ms": int(runs["avg_first_ms"] or 0),
        "adoption": {"feedback_total": fb_total,
                     "adoption_rate": _rate(int(fb["up"] or 0), fb_total),
                     "override_rate": _rate(int(fb["down"] or 0), fb_total)},
        "automation": {"applied_plans": applied_n, "undo_count": undone_n,
                       "undo_rate": _rate(undone_n, applied_n)},
        "derived_coverage": {"kinds": int(derived or 0)},
        "cost_units": float(runs["cost_sum"] or 0),
        "note": "脱敏聚合——不含 judge 分、评测用例与 trace 明细（AI_EVAL §7.8）；"
                "撤销率门禁 ≤15%（GATE-2 G2-5）；首字 SLA ≤3s（〔R55〕）",
        "ai_generated": False,
    }}


@router.get("/platform-ops")
async def platform_ops(session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """平台运营视图（平台管理员；跨租户**聚合值**——不下钻明细）。"""
    if not await _is_platform_admin(session, principal):
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "平台运营视图仅平台管理员"})
    tenants = (await session.execute(_t("SELECT count(*) FROM sys_tenant WHERE status != 4"))).scalar()
    runs30 = (await session.execute(_t(
        "SELECT count(*) AS total, count(*) FILTER (WHERE status = 1) AS ok, "
        "count(*) FILTER (WHERE origin = 'agent') AS delegated "
        "FROM agent_runs WHERE deleted_at IS NULL AND gmt_create_time >= now() - interval '30 days'"))).mappings().first()
    quota = (await session.execute(_t(
        "SELECT COALESCE(sum(tokens_in + tokens_out), 0) AS tokens "
        "FROM llm_calls WHERE gmt_create_time >= now() - interval '30 days'"))).scalar()
    mcp = (await session.execute(_t(
        "SELECT count(*) FILTER (WHERE status = 'approved') AS approved, "
        "count(*) FILTER (WHERE status = 'quarantined') AS quarantined "
        "FROM ai_mcp_server"))).mappings().first()
    total_n = int(runs30["total"] or 0)
    return {"code": "OK", "data": {
        "tenants_active": int(tenants or 0),
        "runs_30d": {"total": total_n, "ok_rate": round(int(runs30["ok"] or 0) / total_n, 3) if total_n else None,
                     "delegated": int(runs30["delegated"] or 0)},
        "tokens_30d": int(quota or 0),
        "mcp_servers": {"approved": int(mcp["approved"] or 0), "quarantined": int(mcp["quarantined"] or 0)},
        "note": "平台侧聚合视图——明细下钻走审计/日志页（权限内）",
        "ai_generated": False,
    }}
