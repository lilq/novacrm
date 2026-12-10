"""A9 运营 AI 入口（D-02；组装层——modules 禁 import ai 的合法通道）。

- POST /ai/ops/config-audit：配置审计（快照系统导出 → 代码预检 + LLM 风险提示；只读，
  改配置走 config.write Plan 由人确认）——agent_id=a9_ops（本路由即其生产调用点）。
- POST /ai/ops/onboard-guide：AI 新人向导（完成度系统统计 → LLM 下一步引导；不创建任何数据）。
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text as _t
from sqlalchemy.ext.asyncio import AsyncSession

from ai.gateway import KillSwitchActive, check_kill_switch
from ai.ledger import AgentRun
from infra.db import provide_session
from infra.llm_gateway import LlmUnavailable
from infra.llm_json import parse_json_object
from infra.snowflake import new_id
from modules.identity.service import PrincipalContext, is_flag_on

from ..deps import actor_of, require_principal
from infra.model_call import call_model

router = APIRouter(prefix="/ai/ops", tags=["ops-ai"])

AGENT_ID = "a9_ops"


async def _precheck(session: AsyncSession, tenant_id: int) -> list[dict]:
    """代码预检（确定性规则——模型只照录不发明）：AI 写/observe 关系、审批流缺失等。"""
    risks: list[dict] = []
    flags = {r.flag: bool(r.enabled) for r in (await session.execute(_t(
        "SELECT flag_key AS flag, enabled FROM sys_feature_flag WHERE tenant_id = :t"),
        {"t": tenant_id})).mappings()}
    if flags.get("ff_auto_write") and not flags.get("ff_observe_shadow", True):
        risks.append({"item": "auto_write_without_observe",
                      "point": "自动写已开启但 observe 影子已关闭——GATE-2 证据链断裂"})
    flows = int((await session.execute(_t(
        "SELECT count(*) FROM approval_flow WHERE tenant_id = :t AND deleted_at IS NULL"),
        {"t": tenant_id})).scalar() or 0)
    if flags.get("ff_auto_write") and flows == 0:
        risks.append({"item": "auto_write_no_flow", "point": "自动写开启且无任何审批流——写路径无人工把关节点"})
    return risks


class AuditBody(BaseModel):
    run: bool = True


@router.post("/config-audit")
async def config_audit(session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """配置审计（D-02 A9）：快照+预检（代码）→ LLM 风险提示（照录预检，不发明）→ 派生层+管理员卡。"""
    if not await is_flag_on(principal.tenant_id, "ff_tools"):
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED"})
    try:
        async def _flag_checker(tenant_id, key):
            return await is_flag_on(tenant_id, key)

        await check_kill_switch(_flag_checker, tenant_id=principal.tenant_id)
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效中"}) from exc
    uid, uname = actor_of(principal)
    risks = await _precheck(session, principal.tenant_id)
    flags = {r.flag: bool(r.enabled) for r in (await session.execute(_t(
        "SELECT flag_key AS flag, enabled FROM sys_feature_flag WHERE tenant_id = :t"),
        {"t": principal.tenant_id})).mappings()}
    changes = int((await session.execute(_t(
        "SELECT count(*) FROM sys_audit_log WHERE tenant_id = :t AND action LIKE 'config%' "
        "AND gmt_create_time >= now() - interval '30 days'"), {"t": principal.tenant_id})).scalar() or 0)
    snapshot = {"flags": flags, "config_changes_30d": changes,
                "undo_hours": 72, "precheck_risks": risks}
    from ai.skill_registry import try_resolve_skill

    spec = await try_resolve_skill(session, principal.tenant_id, "ops.config_audit",
                                   agent_id=AGENT_ID)
    body, version, _dc = ((spec.body, spec.version, spec.max_data_class) if spec
                          else (None, "unknown", None))
    import json as _json

    try:
        result = await call_model(tenant_id=principal.tenant_id, route_key="*.evaluate",
                                       agent_id=AGENT_ID, skill_version=version,
                                       call_data_class=_dc,
                                       system=body or "你是配置审计助手：只输出 JSON。",
                                       user_content=f"配置快照与预检结果：\n{_json.dumps(snapshot, ensure_ascii=False)}\n"
                                                    "按 rubric 输出 JSON（risks 照录预检项，不发明新检测）。",
                                       response_json=True, max_tokens=500, temperature=0.2)
    except LlmUnavailable as exc:
        # 模型不可用 → 确定性预检结果照给（degraded 显式），而不是 500
        value = {"conclusion": "模型暂不可用——以下为确定性预检结果",
                 "risks": risks, "suggestion": "待模型恢复后重跑配置审计"}
        await session.execute(_t(
            "DELETE FROM ai_derived WHERE tenant_id = :t AND obj_type = 'tenant' AND obj_id = 0 "
            "AND kind = 'ops.config_audit'"), {"t": principal.tenant_id})
        await session.execute(_t(
            "INSERT INTO ai_derived (id, tenant_id, obj_type, obj_id, kind, value, evidence, confidence, "
            "skill_id, skill_version, agent_id, run_id, model, source_trust, actor_type, creator_id, creator_name, "
            "gmt_create_time) VALUES (:id, :t, 'tenant', 0, 'ops.config_audit', CAST(:v AS jsonb), CAST(:e AS jsonb), "
            "0.0, 'ops.config_audit', :sv, :ag, NULL, NULL, 'auto_derived', 2, :c, :cn, now())"),
            {"id": new_id(), "t": principal.tenant_id,
             "v": json.dumps(value, ensure_ascii=False, default=str),
             "e": json.dumps(snapshot, ensure_ascii=False, default=str),
             "sv": version, "ag": AGENT_ID, "c": uid, "cn": uname})
        await session.commit()
        return {"code": "OK", "data": {"ai_generated": False, "degraded": True,
                                       "degraded_reason": "LLM 不可用", **value,
                                       "snapshot": snapshot}}
    parsed = parse_json_object(result.content) or {}
    value = {"conclusion": str(parsed.get("conclusion") or "")[:300],
             "risks": parsed.get("risks") or risks, "suggestion": str(parsed.get("suggestion") or "")[:300]}
    await session.execute(_t(
        "DELETE FROM ai_derived WHERE tenant_id = :t AND obj_type = 'tenant' AND obj_id = 0 "
        "AND kind = 'ops.config_audit'"), {"t": principal.tenant_id})
    await session.execute(_t(
        "INSERT INTO ai_derived (id, tenant_id, obj_type, obj_id, kind, value, evidence, confidence, "
        "skill_id, skill_version, agent_id, run_id, model, source_trust, actor_type, creator_id, creator_name, "
        "gmt_create_time) VALUES (:id, :t, 'tenant', 0, 'ops.config_audit', CAST(:v AS jsonb), CAST(:e AS jsonb), "
        "0.85, 'ops.config_audit', :sv, :ag, :rid, :m, 'auto_derived', 2, :c, :cn, now())"),
        {"id": new_id(), "t": principal.tenant_id,
         "v": json.dumps(value, ensure_ascii=False, default=str),
         "e": json.dumps(snapshot, ensure_ascii=False, default=str),
         "sv": version, "ag": AGENT_ID, "rid": new_id(), "m": result.model, "c": uid, "cn": uname})
    session.add(AgentRun(id=new_id(), tenant_id=principal.tenant_id, agent_id=AGENT_ID,
                         skill="ops.config_audit", skill_version=version, trigger="web_ui",
                         queue_class="batch", status=1, turns=1,
                         tokens_in=result.tokens_in, tokens_out=result.tokens_out,
                         model=result.model, endpoint_id=None, latency_ms=None, first_token_ms=None,
                         degraded=False, tool_calls=[], creator_id=uid, creator_name=uname))
    await session.commit()
    return {"code": "OK", "data": {"ai_generated": True, **value, "snapshot": snapshot}}


class GuideBody(BaseModel):
    user_id: int | None = None
    role: str = Field(default="sales", max_length=20)
    days_since_join: int = Field(default=0, ge=0, le=3650)


@router.post("/onboard-guide")
async def onboard_guide(body: GuideBody, session: AsyncSession = Depends(provide_session),
                        principal: PrincipalContext = Depends(require_principal)):
    """AI 新人向导（D-02 A9）：完成度系统统计 → LLM 下一步引导（不创建任何数据）。"""
    if not await is_flag_on(principal.tenant_id, "ff_tools"):
        raise HTTPException(status_code=403, detail={"code": "AI.DISABLED"})
    try:
        async def _flag_checker(tenant_id, key):
            return await is_flag_on(tenant_id, key)

        await check_kill_switch(_flag_checker, tenant_id=principal.tenant_id)
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效中"}) from exc
    uid, uname = actor_of(principal)
    target_uid = body.user_id or uid
    done_rows = (await session.execute(_t(
        "SELECT DISTINCT action FROM sys_audit_log WHERE tenant_id = :t AND actor_id = :u "
        "AND category IN ('CRM','KB','AI') LIMIT 20"),
        {"t": principal.tenant_id, "u": target_uid})).mappings().all()
    done_actions = {r["action"] for r in done_rows}
    core = [("导入线索", "lead.created"), ("创建客户", "customer.created"),
            ("提交审批", "approval.submitted"), ("使用问数", "nl2sql.query")]
    done, not_done = [], []
    for label, act in core:
        (done if any(act in a for a in done_actions) else not_done).append(label)
    factpack = {"role": body.role, "done": done, "not_done": not_done,
                "days_since_join": body.days_since_join}
    from ai.skill_registry import try_resolve_skill

    spec = await try_resolve_skill(session, principal.tenant_id, "ops.onboard_guide",
                                   agent_id=AGENT_ID)
    body_text, version, _dc = ((spec.body, spec.version, spec.max_data_class) if spec
                               else (None, "unknown", None))
    import json as _json
    import time as _time

    _t0 = _time.perf_counter()
    try:
        result = await call_model(tenant_id=principal.tenant_id, route_key="*.evaluate",
                                       agent_id=AGENT_ID, skill_version=version,
                                       call_data_class=_dc,
                                       system=body_text or "你是新人向导：只输出 JSON。",
                                       user_content=f"引导事实包：\n{_json.dumps(factpack, ensure_ascii=False)}\n"
                                                    "按 rubric 输出 JSON。",
                                       response_json=True, max_tokens=500, temperature=0.3)
    except LlmUnavailable as exc:
        value = {"conclusion": "模型暂不可用——先完成下列未完成项",
                 "steps": [{"step": s, "why": "基础使用路径"} for s in not_done]}
        await session.execute(_t(
            "DELETE FROM ai_derived WHERE tenant_id = :t AND obj_type = 'user' AND obj_id = :u "
            "AND kind = 'ops.onboard_guide'"), {"t": principal.tenant_id, "u": target_uid})
        await session.execute(_t(
            "INSERT INTO ai_derived (id, tenant_id, obj_type, obj_id, kind, value, evidence, confidence, "
            "skill_id, skill_version, agent_id, run_id, model, source_trust, actor_type, creator_id, creator_name, "
            "gmt_create_time) VALUES (:id, :t, 'user', :u, 'ops.onboard_guide', CAST(:v AS jsonb), CAST(:e AS jsonb), "
            "0.0, 'ops.onboard_guide', :sv, :ag, NULL, NULL, 'auto_derived', 2, :c, :cn, now())"),
            {"id": new_id(), "t": principal.tenant_id, "u": target_uid,
             "v": json.dumps(value, ensure_ascii=False, default=str),
             "e": json.dumps(factpack, ensure_ascii=False, default=str),
             "sv": version, "ag": AGENT_ID, "c": uid, "cn": uname})
        await session.commit()
        return {"code": "OK", "data": {"ai_generated": False, "degraded": True,
                                       "degraded_reason": "LLM 不可用", **value,
                                       "factpack": factpack}}
    _latency_ms = int((_time.perf_counter() - _t0) * 1000)
    parsed = parse_json_object(result.content) or {}
    value = {"conclusion": str(parsed.get("conclusion") or "")[:300],
             "steps": parsed.get("steps") or []}
    await session.execute(_t(
        "DELETE FROM ai_derived WHERE tenant_id = :t AND obj_type = 'user' AND obj_id = :u "
        "AND kind = 'ops.onboard_guide'"), {"t": principal.tenant_id, "u": target_uid})
    await session.execute(_t(
        "INSERT INTO ai_derived (id, tenant_id, obj_type, obj_id, kind, value, evidence, confidence, "
        "skill_id, skill_version, agent_id, run_id, model, source_trust, actor_type, creator_id, creator_name, "
        "gmt_create_time) VALUES (:id, :t, 'user', :u, 'ops.onboard_guide', CAST(:v AS jsonb), CAST(:e AS jsonb), "
        "0.85, 'ops.onboard_guide', :sv, :ag, :rid, :m, 'auto_derived', 2, :c, :cn, now())"),
        {"id": new_id(), "t": principal.tenant_id, "u": target_uid,
         "v": json.dumps(value, ensure_ascii=False, default=str),
         "e": json.dumps(factpack, ensure_ascii=False, default=str),
         "sv": version, "ag": AGENT_ID, "rid": new_id(), "m": result.model, "c": uid, "cn": uname})
    # 记账（AI_DESIGN §10.1：每次 AI 运行入 agent_runs；此前向导路径漏记）
    session.add(AgentRun(id=new_id(), tenant_id=principal.tenant_id, agent_id=AGENT_ID,
                         skill="ops.onboard_guide", skill_version=version, trigger="web_ui",
                         queue_class="standard", status=1, turns=1,
                         tokens_in=result.tokens_in, tokens_out=result.tokens_out,
                         model=result.model, endpoint_id=None, latency_ms=_latency_ms,
                         first_token_ms=None, degraded=False, tool_calls=[],
                         creator_id=uid, creator_name=uname))
    await session.commit()
    return {"code": "OK", "data": {"ai_generated": True, **value, "factpack": factpack}}
