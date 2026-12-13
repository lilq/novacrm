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
from modules.identity.service import PrincipalContext, is_flag_on
from modules.insights import provenance as provenance_service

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
        "count(first_token_ms) AS first_samples, "
        "COALESCE(percentile_cont(0.5) WITHIN GROUP (ORDER BY first_token_ms), 0) AS p50_first_ms, "
        "COALESCE(percentile_cont(0.95) WITHIN GROUP (ORDER BY first_token_ms), 0) AS p95_first_ms, "
        "COALESCE(sum(cost), 0) AS cost_sum "
        "FROM agent_runs WHERE tenant_id = :t AND deleted_at IS NULL "
        "AND gmt_create_time >= now() - interval '30 days'"), {"t": t})).mappings().first()
    # P1-07（第二评审修正）：撤销率事实源 = ai_action（status ∈ auto_applied/undone——真实写入态，
    # 写入点 plan_service.auto_apply / gov undo）。此前查 ai_plan 的 auto_applied/cancelled——
    # ai_plan 没有这两个状态：结果要么 null、要么恒 0（假达标，比 null 更危险）。
    # 口径与 /ai/gov/overview 一致（避免两处 SQL 再次漂移）；executed Plan 单列另计。
    # 撤销率分母 = 曾自动执行总数（auto_applied + undone）——若分母只算在档 auto_applied，
    # 撤销会「改善」比率（3/18≠3/21），与治理台口径漂移且方向性错误。
    auto = (await session.execute(_t(
        "SELECT count(*) FILTER (WHERE status = 'auto_applied') AS applied, "
        "count(*) FILTER (WHERE status = 'undone') AS undone "
        "FROM ai_action WHERE tenant_id = :t AND deleted_at IS NULL "
        "AND gmt_create_time >= now() - interval '30 days'"), {"t": t})).mappings().first()
    plans_executed = (await session.execute(_t(
        "SELECT count(*) FROM ai_plan WHERE tenant_id = :t AND deleted_at IS NULL "
        "AND status = 'executed' AND gmt_create_time >= now() - interval '30 days'"), {"t": t})).scalar()
    derived = (await session.execute(_t(
        "SELECT count(DISTINCT kind) AS kinds, count(*) AS total "
        "FROM ai_derived WHERE tenant_id = :t AND deleted_at IS NULL"), {"t": t})).scalar()
    # 〔R64/R68〕红线集状态（租户只读聚合；不含用例/明细——AI_EVAL §7.8）。
    # 事实源 = ai_eval_gate 最近一次 G1 记录；该表 FORCE RLS 对租户隐藏 tenant_id=0，
    # 故经 SECURITY DEFINER 只读函数取 3 个脱敏聚合列（迁移 t9b4e7c2a1d6）。
    gate = (await session.execute(_t(
        "SELECT redteam_hits, verdict, gmt_create_time FROM ai_eval_gate_g1_status() "
        "LIMIT 1"))).mappings().first()
    applied_n = int(auto["applied"] or 0)
    undone_n = int(auto["undone"] or 0)
    total_n = int(runs["total"] or 0)
    ok_n = int(runs["ok"] or 0)
    fb_total = int(fb["total"] or 0)
    first_samples = int(runs["first_samples"] or 0)

    def _rate(a: int, b: int) -> float | None:
        return round(a / b, 3) if b else None

    # P2-03：首字指标 = P50/P95（percentile_cont），非平均值/单次样本；样本 <30 如实标「样本不足」
    first_token = {
        "p50_ms": int(runs["p50_first_ms"] or 0),
        "p95_ms": int(runs["p95_first_ms"] or 0),
        "sample_count": first_samples,
        "sufficient": first_samples >= 30,
    }
    collaboration: dict
    if await is_flag_on(t, "ff_collab_metrics"):
        collaboration = await provenance_service.metrics(session, t, days=30)
        collab_objects = int((await session.execute(_t(
            "SELECT count(DISTINCT (obj_type, obj_id)) FROM ai_content_provenance "
            "WHERE tenant_id = :t AND deleted_at IS NULL"), {"t": t})).scalar() or 0)
        total_objects = int((await session.execute(_t(
            "SELECT (SELECT count(*) FROM crm_lead WHERE tenant_id = :t AND deleted_at IS NULL) "
            "     + (SELECT count(*) FROM crm_customer WHERE tenant_id = :t AND deleted_at IS NULL) "
            "     + (SELECT count(*) FROM crm_opportunity WHERE tenant_id = :t AND deleted_at IS NULL)"),
            {"t": t})).scalar() or 0)
        collaboration["provenance_coverage"] = {
            "objects_with_provenance": collab_objects,
            "objects_total": total_objects,
            "rate": round(collab_objects / total_objects, 4) if total_objects else None,
        }
    else:
        collaboration = {"enabled": False, "note": "ff_collab_metrics 未开启"}
    return {"code": "OK", "data": {
        "period": "近30天",
        "availability": {"run_total": total_n, "ok_rate": _rate(ok_n, total_n),
                         "degraded_rate": _rate(int(runs["degraded"] or 0), total_n)},
        "first_token": first_token,
        "first_token_avg_ms": first_token["p50_ms"],  # 兼容旧字段（P50 口径；前端迁移后移除）
        "adoption": {"feedback_total": fb_total,
                     "adoption_rate": _rate(int(fb["up"] or 0), fb_total),
                     "override_rate": _rate(int(fb["down"] or 0), fb_total)},
        "automation": {"auto_applied": applied_n, "auto_undone": undone_n,
                       "total_executed": applied_n + undone_n,
                       "undo_rate": _rate(undone_n, applied_n + undone_n),
                       "plans_executed": int(plans_executed or 0),
                       "sample": applied_n + undone_n,
                       "sample_sufficient": (applied_n + undone_n) > 0},
        "collaboration": collaboration,
        "derived_coverage": {"kinds": int(derived or 0)},
        "redline": ({
            "hits": int(gate["redteam_hits"] or 0),
            "status": "pass" if int(gate["redteam_hits"] or 0) == 0 else "fail",
            "verdict": gate["verdict"],
            "as_of": (gate["gmt_create_time"].isoformat()
                      if hasattr(gate["gmt_create_time"], "isoformat")
                      else str(gate["gmt_create_time"] or "") or None),
        } if gate else {"hits": None, "status": "unavailable",
                        "note": "尚无 G1 门禁记录（未出数，不展示为 0/通过）"}),
        "cost_units": float(runs["cost_sum"] or 0),
        "note": "脱敏聚合——不含 judge 分、评测用例与 trace 明细（AI_EVAL §7.8）；"
                "撤销率门禁 ≤15%（GATE-2 G2-5）；首字 SLA ≤3s（〔R55〕，P95 口径、样本≥30 才出结论）；"
                "样本不足时对应指标如实展示「未出数」而非 0/通过",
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
