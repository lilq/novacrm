"""AI 问数路由（I7；P36；PRD §5.8；A7 a7_analyst）。

- POST /ai/ask-data：自然语言 → 只读 SQL → sqlglot 安全层 → 经工具注册表（sql.ro_query，READ）执行
- GET  /ai/ask-data/history：问答历史（审计账本，本人最近 50 条）
门控：ff_nl2sql（默认关）+ 全局止血。执行只走 novacrm_nl2sql_ro（只授只读安全视图）、READ ONLY 事务、
statement_timeout 5s、强制 LIMIT 1000；审计原始与改写后的 SQL。
本文件是组装层：modules/nl2sql 不 import ai/，工具调用与运行账本（agent_runs）在这里完成。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.gateway import KillSwitchActive, check_kill_switch
from ai.ledger import AgentRun
from ai.tools.registry import ToolCallContext, ToolError, get_registry
from infra.db import provide_session
from infra.llm_gateway import LlmUnavailable
from infra.snowflake import new_id
from modules.identity.models import SysAuditLog
from modules.identity.service import PrincipalContext, is_flag_on
from modules.nl2sql import service as nl

from ..deps import actor_of, require_principal

router = APIRouter(prefix="/ai", tags=["nl2sql"])


class AskBody(BaseModel):
    question: str = Field(min_length=4, max_length=500)


async def _flag_checker(tenant_id, key):
    return await is_flag_on(tenant_id, key)


@router.post("/ask-data")
async def ask_data(body: AskBody, session: AsyncSession = Depends(provide_session),
                   principal: PrincipalContext = Depends(require_principal)):
    """AI 问数：表格 + 口径说明；无把握时明确说数据不足，不编数。"""
    if not await is_flag_on(principal.tenant_id, "ff_nl2sql"):
        raise HTTPException(status_code=403, detail={"code": "NL2SQL.DISABLED",
                                                     "message": "AI 问数未开启（ff_nl2sql），请管理员在设置页开启"})
    try:
        await check_kill_switch(_flag_checker, tenant_id=principal.tenant_id)
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效中，问数暂不可用"}) from exc
    uid, uname = actor_of(principal)
    from ai.skill_registry import try_resolve_skill

    _spec = await try_resolve_skill(session, principal.tenant_id, nl.SKILL_TAG,
                                    agent_id="a7_analyst")
    try:
        plan = await nl.ask(session, principal, body.question,
                            skill_body=_spec.body if _spec else None,
                            skill_version=_spec.version if _spec else nl.SKILL_VERSION,
                            skill_data_class=_spec.max_data_class if _spec else None)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": [str(exc)]}) from exc
    except LlmUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": "LLM.UNAVAILABLE", "message": str(exc)}) from exc

    result, status, error = None, "insufficient" if plan["rejected_reason"] == "数据不足" else "rejected", plan["rejected_reason"]
    if plan["sql"] is not None:
        # 执行经工具注册表：READ 工具同样走统一判定链（global_forbidden / rbac / 幂等 / 超时 / 记账）
        ctx = ToolCallContext(run_id=plan["run_id"], tenant_id=principal.tenant_id, user_id=uid,
                              permissions=principal.permissions, caller_tokens=list(principal.caller_tokens),
                              data_scope=principal.data_scope, agent_id="a7_analyst",
                              realname=principal.realname)
        if _spec is not None:
            from ai.policy.kernel import Effect

            ctx.skill_max_effect = Effect(_spec.max_effect)
            ctx.skill_tools_allow = set(_spec.tools_allow)
        # D25：overlay 收窄在问数执行期同样生效（disable / tools.deny / max_effect）
        from ai.plan_service import effective_overlay

        _overlay = await effective_overlay(session, principal.tenant_id, "a7_analyst",
                                           nl.SKILL_TAG)
        from ai.contracts import EFFECT_ORDER

        _deny = set(((_overlay.get("tighten") or {}).get("tools.deny") or []))
        _cap = _overlay.get("max_effect")
        if _overlay.get("disable") or "sql.ro_query" in _deny or (
                _cap and EFFECT_ORDER["READ"] > EFFECT_ORDER.get(str(_cap), 99)):
            raise HTTPException(status_code=403, detail={
                "code": "TOOL.PERM_DENIED",
                "message": "租户/Agent overlay 已停用问数工具（不重试）"})
        ctx.overlay_max = _overlay.get("max_effect")
        ctx.overlay_deny_tools = _deny
        try:
            result = await get_registry().call(ctx, "sql.ro_query", {"sql": plan["sql"]})
            status, error = "ok", None
        except ToolError as exc:
            status, error = "failed", str(getattr(exc, "code", "TOOL.ERROR"))
    llm = plan["llm"]
    rows = (result or {}).get("rows") or []
    shown = rows[:nl.DISPLAY_ROWS]
    session.add(AgentRun(
        id=plan["run_id"], tenant_id=principal.tenant_id, agent_id=nl.AGENT_ID, skill=nl.SKILL_TAG,
        skill_version=plan.get("skill_version") or nl.SKILL_VERSION, trace_id=plan.get("trace_id"),
        trigger="web_ui", queue_class="interactive",
        status=1 if status == "ok" else 2, turns=plan["turns"], tokens_in=llm["tokens_in"], tokens_out=llm["tokens_out"],
        cost=(llm.get("cost") or 0),  # B-W04
        model=llm["model"], endpoint_id=llm["endpoint_id"], latency_ms=plan["latency_ms"],
        first_token_ms=llm["first_token_ms"], degraded=False, error=(error or "")[:400] or None,
        tool_calls=([{"tool_id": "sql.ro_query", "verdict": "executed" if status == "ok" else "failed",
                      "effect_declared": "READ", "effect_decided": "READ", "tables": plan["tables"]}]
                    if plan["sql"] is not None else []),
        creator_id=uid, creator_name=uname,
    ))
    # 审计原始与改写后的 SQL（CONTRACTS §3.4）；C-R06 起审计三件齐：SMQ + 编译/改写 SQL + guard 判定同存
    # 2026-11-28 核查收口：改走 audit_write 入哈希链（此前散点 add 不入链，链覆盖面只有 ai_plan）
    from infra.audit_chain import audit_write

    await audit_write(session, principal.tenant_id, category="AI", actor_type=1, actor_id=uid,
                      actor_name=uname, action="nl2sql.query", target_type="agent_run",
                      target_id=str(plan["run_id"]),
                      before={"question": body.question, "sql_original": plan["sql_original"],
                              "smq_raw": plan.get("smq_raw")},
                      after={"sql_rewritten": plan["sql"], "status": status, "reason": error,
                             "tables": plan["tables"], "guard": plan.get("guard"),
                             "explain": plan.get("explain"), "row_count": len(rows),
                             "latency_ms": plan["latency_ms"]})
    data = {
        "run_id": str(plan["run_id"]), "status": status,
        "note": "数据不足：当前只读视图无法回答这个问题" if status == "insufficient" else plan["note"],
        "question": body.question, "sql_original": plan["sql_original"], "sql": plan["sql"],
        "source": {"views": plan["tables"], "filters": "租户内 · 你的数据范围内 · 只读安全视图"},
        "latency_ms": plan["latency_ms"],
        # C-R06 审计三件透传（前端 SourcePanel 渲染：SMQ/编译SQL/guard/EXPLAIN）
        "smq_raw": plan.get("smq_raw"), "guard": plan.get("guard"), "explain": plan.get("explain"),
    }
    if status == "ok":
        data.update({"columns": result["columns"], "rows": shown, "row_count": len(rows),
                     "truncated": result["truncated"], "limit": result["limit"]})
    else:
        data["reason"] = error
        if status != "insufficient" or plan["suggest_reports"]:
            data["suggest_reports"] = True
            data["hint"] = "连续未能生成可执行的查询——建议改用内置报表（P35）查看。"
    # V3-P1-5：问数口径匹配（只读；失败不阻断查询结果）
    try:
        from sqlalchemy import or_ as _or

        from modules.semantic.models import SemanticMetric, SemanticTerm
        from modules.semantic.service import match_metrics

        _metrics = (await session.execute(select(SemanticMetric).where(
            _or(SemanticMetric.tenant_id == principal.tenant_id, SemanticMetric.tenant_id == 0),
            SemanticMetric.status == 1, SemanticMetric.deleted_at.is_(None)).limit(200))).scalars().all()
        _terms = (await session.execute(select(SemanticTerm).where(
            _or(SemanticTerm.tenant_id == principal.tenant_id, SemanticTerm.tenant_id == 0),
            SemanticTerm.status == 1, SemanticTerm.deleted_at.is_(None)).limit(200))).scalars().all()
        _syn: dict[str, list[str]] = {}
        for t in _terms:
            _syn.setdefault(str(t.target_id), []).extend(t.synonyms or [])
        data["semantic_metrics"] = match_metrics(body.question, [
            {"id": str(m.id), "name": m.name, "view": m.view_name, "column": m.column_name,
             "description": m.description, "unit": m.unit, "formula_sql": m.formula_sql,
             "synonyms": _syn.get(str(m.id), [])} for m in _metrics])
    except Exception:
        data["semantic_metrics"] = []
    await session.commit()
    return {"code": "OK", "data": data}


@router.get("/ask-data/history")
async def ask_history(session: AsyncSession = Depends(provide_session),
                      principal: PrincipalContext = Depends(require_principal)):
    """问答历史（本人最近 50 条）。"""
    if not await is_flag_on(principal.tenant_id, "ff_nl2sql"):
        raise HTTPException(status_code=403, detail={"code": "NL2SQL.DISABLED"})
    rows = (await session.execute(
        select(SysAuditLog).where(SysAuditLog.tenant_id == principal.tenant_id,
                                  SysAuditLog.category == "AI", SysAuditLog.action == "nl2sql.query",
                                  SysAuditLog.actor_id == principal.user_id)
        .order_by(SysAuditLog.id.desc()).limit(50))).scalars().all()
    return {"code": "OK", "data": [
        {"question": (r.before or {}).get("question"), "sql": (r.after or {}).get("sql_rewritten"),
         "status": (r.after or {}).get("status"), "row_count": (r.after or {}).get("row_count"),
         "time": r.gmt_create_time} for r in rows]}


# ── B-R07 语义层（〔K12〕）：只读查询（全体成员）+ 口径写入（租户管理员，maker-checker）──

@router.get("/semantic")
async def semantic_list(principal: PrincipalContext = Depends(require_principal),
                        session: AsyncSession = Depends(provide_session), view: str | None = None):
    """语义层只读（AI/成员共用；formula_sql 随行返回但生成路径不接受模型产出）。"""
    from sqlalchemy import or_ as _or

    from modules.semantic.models import SemanticDim, SemanticMetric, SemanticTerm

    tenancy = _or(SemanticMetric.tenant_id == principal.tenant_id, SemanticMetric.tenant_id == 0)
    q = select(SemanticMetric).where(tenancy, SemanticMetric.status == 1, SemanticMetric.deleted_at.is_(None))
    if view:
        q = q.where(SemanticMetric.view_name == view)
    rows = (await session.execute(q.order_by(SemanticMetric.view_name, SemanticMetric.column_name)
                                  .limit(200))).scalars().all()
    dq = select(SemanticDim).where(
        _or(SemanticDim.tenant_id == principal.tenant_id, SemanticDim.tenant_id == 0),
        SemanticDim.status == 1, SemanticDim.deleted_at.is_(None))
    if view:
        dq = dq.where(SemanticDim.view_name == view)
    dims = (await session.execute(dq.limit(200))).scalars().all()
    tq = select(SemanticTerm).where(
        _or(SemanticTerm.tenant_id == principal.tenant_id, SemanticTerm.tenant_id == 0),
        SemanticTerm.status == 1, SemanticTerm.deleted_at.is_(None))
    terms = (await session.execute(tq.limit(200))).scalars().all()
    conflicts = await _conflicts(session, principal.tenant_id)
    return {"code": "OK", "data": {
        "metrics": [
            {"id": str(r.id), "view": r.view_name, "column": r.column_name, "name": r.name,
             "description": r.description, "unit": r.unit, "formula_sql": r.formula_sql,
             "platform": r.tenant_id == 0} for r in rows],
        "dimensions": [
            {"id": str(r.id), "view": r.view_name, "column": r.column_name, "name": r.name,
             "values": r.values_json, "description": r.description,
             "platform": r.tenant_id == 0} for r in dims],
        "terms": [
            {"id": str(r.id), "name": r.name, "synonyms": r.synonyms, "target_id": str(r.target_id),
             "view": r.view_name, "description": r.description,
             "platform": r.tenant_id == 0} for r in terms],
        "conflicts": conflicts}}


@router.get("/semantic/lineage")
async def semantic_lineage(metric_id: int, principal: PrincipalContext = Depends(require_principal),
                           session: AsyncSession = Depends(provide_session)):
    """指标血缘：公式依赖视图 + 同视图维度 + 术语别名（只读）。"""
    from sqlalchemy import or_ as _or

    from modules.semantic.models import SemanticDim, SemanticMetric, SemanticTerm
    from modules.semantic.service import lineage as build_lineage

    row = (await session.execute(select(SemanticMetric).where(
        SemanticMetric.id == metric_id,
        _or(SemanticMetric.tenant_id == principal.tenant_id, SemanticMetric.tenant_id == 0),
        SemanticMetric.status == 1, SemanticMetric.deleted_at.is_(None)))).scalars().first()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "COMMON.NOT_FOUND"})
    dims = (await session.execute(select(SemanticDim).where(
        _or(SemanticDim.tenant_id == principal.tenant_id, SemanticDim.tenant_id == 0),
        SemanticDim.view_name == row.view_name, SemanticDim.status == 1,
        SemanticDim.deleted_at.is_(None)).limit(50))).scalars().all()
    terms = (await session.execute(select(SemanticTerm).where(
        _or(SemanticTerm.tenant_id == principal.tenant_id, SemanticTerm.tenant_id == 0),
        SemanticTerm.target_id == row.id, SemanticTerm.status == 1,
        SemanticTerm.deleted_at.is_(None)).limit(50))).scalars().all()
    metric = {"id": str(row.id), "name": row.name, "view": row.view_name, "column": row.column_name,
              "description": row.description, "unit": row.unit, "formula_sql": row.formula_sql}
    return {"code": "OK", "data": build_lineage(
        metric,
        [{"id": str(d.id), "name": d.name, "column": d.column_name, "values": d.values_json}
         for d in dims],
        [{"id": str(t.id), "name": t.name, "synonyms": t.synonyms} for t in terms])}


async def _conflicts(session, tenant_id: int) -> list[dict]:
    from modules.semantic.service import detect_conflicts

    try:
        return await detect_conflicts(session, tenant_id)
    except Exception:
        return []


class SemanticUpsert(BaseModel):
    view_name: str = Field(min_length=3, max_length=64)
    column_name: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=128)
    description: str = Field(default="", max_length=512)
    formula_sql: str | None = Field(default=None, max_length=2000)
    unit: str | None = Field(default=None, max_length=32)


@router.put("/semantic")
async def semantic_upsert(body: SemanticUpsert, principal: PrincipalContext = Depends(require_principal),
                          session: AsyncSession = Depends(provide_session)):
    """口径写入（租户管理员 only；maker-checker：改他人 published 行 → pending 第二人确认）。"""
    from modules.identity.models import SysMembershipRole, SysRole
    from sqlalchemy import select as _select

    roles = (await session.execute(
        _select(SysRole.code).join(SysMembershipRole, SysMembershipRole.role_id == SysRole.id)
        .where(SysMembershipRole.membership_id == principal.membership_id))).scalars().all()
    if "tenant_admin" not in roles and "*" not in roles:
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "语义层口径变更仅租户管理员可操作"})
    from modules.semantic.service import upsert_metric

    out = await upsert_metric(session, principal.tenant_id,
                              (principal.user_id, principal.realname), body.model_dump())
    await session.commit()
    return {"code": "OK", "data": out}


class SemanticReview(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")


@router.post("/semantic/metric/{metric_id}/review")
async def semantic_review(metric_id: int, body: SemanticReview,
                          principal: PrincipalContext = Depends(require_principal),
                          session: AsyncSession = Depends(provide_session)):
    """口径变更第二人确认（maker-checker 的 checker 步；reviewer ≠ 提交人，SKILLS §8.2）。"""
    from modules.identity.models import SysMembershipRole, SysRole
    from sqlalchemy import select as _select

    roles = (await session.execute(
        _select(SysRole.code).join(SysMembershipRole, SysMembershipRole.role_id == SysRole.id)
        .where(SysMembershipRole.membership_id == principal.membership_id))).scalars().all()
    if "tenant_admin" not in roles and "*" not in roles:
        raise HTTPException(status_code=403, detail={"code": "AUTHZ.ROLE_REQUIRED",
                                                     "message": "语义层口径确认仅租户管理员可操作"})
    from modules.semantic.service import SemanticConflict, review_metric

    try:
        out = await review_metric(session, principal.tenant_id,
                                  (principal.user_id, principal.realname), metric_id, body.decision)
    except SemanticConflict as exc:
        raise HTTPException(status_code=403, detail={"code": "MAKER_CHECKER.SELF_REVIEW",
                                                     "message": str(exc)})
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "SEMANTIC.NOT_FOUND",
                                                     "message": str(exc)})
    await session.commit()
    return {"code": "OK", "data": out}
