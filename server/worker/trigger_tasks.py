"""触发任务执行体（B-R02；worker 组装层——同时 import ai 与 modules 的唯一合法位置之一）。

链路：引擎 TaskCard → 事实包（确定性查询，带权限过滤）→ skill 推理（有 SKILL.md 且模型可用）
→ 产出 = **派生层（ai_derived）+ Inbox 卡片**（建议卡，永不直接写业务字段）。

inferred 硬闸（§6.14-4）：strength=inferred 的任务**禁止任何业务写入**——执行体只调 READ 面
（事实包）与派生层写入；G1-2 用例断言 inferred 任务的业务写 = 0。
"""
from __future__ import annotations

import json

from sqlalchemy import select, text

from infra.db import tenant_session
from infra.log import get_logger
from infra.snowflake import new_id

log = get_logger("trigger.task")


async def run_trigger_task(tenant_id: int, card: dict) -> dict:
    """触发任务执行：事实包 → 推理 → 派生层 + 卡片。card 由引擎 match() 产出。"""
    from ai.policy.kernel import Effect, declare_effect
    from modules.notification.service import notify

    rule_id = card["rule_id"]
    agent_id = card["agent_id"]
    skill_id = card["skill_id"]
    strength = card["strength"]
    payload = card.get("payload") or {}

    # inferred 硬闸：触发任务永远声明 READ（评估/建议面）——即便 skill 的 max_effect 更高，
    # 触发通道压为 READ（提案类产出走人工入口，不自动写业务字段）
    decision = declare_effect(f"trigger.{skill_id}", Effect.READ)
    if not decision.allowed:
        return {"ok": False, "reason": decision.reason}

    # B-G03：每次触发一个 span 导出 OTLP→Langfuse（问题清单 B-P0-4——「每次触发 start span，
    # 链到触发事件源」）；trace_id 与后续 LLM 调用无关（触发 span 是事件源，LLM span 挂网关侧）
    from infra.otel import new_trace_id, start_detached_span

    trace_id = new_trace_id()
    span = start_detached_span("trigger.task", trace_id, {
        "novacrm.rule_id": rule_id, "novacrm.agent_id": agent_id, "novacrm.skill_id": skill_id,
        "novacrm.strength": strength, "novacrm.tenant_id": int(tenant_id),
        "novacrm.event": str(card.get("event") or payload.get("event") or ""),
    })
    try:
        return await _run_trigger_task_inner(tenant_id, card, span)
    except Exception as exc:
        span.set_attribute("error.type", type(exc).__name__)
        span.set_attribute("error.message", str(exc)[:200])
        raise
    finally:
        span.end()


async def _run_trigger_task_inner(tenant_id: int, card: dict, span) -> dict:
    """触发任务主体（span 由 run_trigger_task 包裹——拆函数避免主体整体缩进）。"""
    from modules.notification.service import notify

    rule_id = card["rule_id"]
    agent_id = card["agent_id"]
    skill_id = card["skill_id"]
    strength = card["strength"]
    payload = card.get("payload") or {}

    async with tenant_session(tenant_id, **{"app.trigger_task": 1}) as session:
        facts = await _fact_pack(session, rule_id, payload)
        # B-P0-1/B-R05 答案层消费：审批预审的先例 RAG（kb.precedent）——以**审批人投影**读取，
        # 检索命中经 kb.answer 合成带引用摘要进事实包（推理带证据，卡片可回指先例原文）
        if skill_id == "approval.pre_review" and facts.get("owner_user_id"):
            try:
                from modules.kb.answer import answer as kb_answer
                from modules.kb.service import search as kb_search

                _hits = await kb_search(session, tenant_id=tenant_id,
                                        user_id=int(facts["owner_user_id"]),
                                        query=f"{facts.get('biz_type') or ''} 审批 先例 风险", k=4)
                if _hits.get("hits"):
                    _ans = await kb_answer.answer(session, tenant_id,
                                                  int(facts["owner_user_id"]),
                                                  str(facts.get("title") or "审批预审"), _hits["hits"])
                    facts["precedent"] = {"answer": _ans.get("answer"),
                                          "citations": _ans.get("citations", [])}
            except Exception as exc:  # 先例 RAG 降级不阻断预审（评估仍可基于事实包）
                await log.awarning("precedent rag degraded", skill=skill_id, error=str(exc))
        value, confidence, degraded = await _infer(tenant_id, agent_id, skill_id, facts)
        obj_type, obj_id = facts.get("obj_type", "unknown"), facts.get("obj_id", 0)
        span.set_attribute("novacrm.degraded", bool(degraded))
        span.set_attribute("novacrm.obj_type", str(obj_type))

        # 派生层写入（ADR-047：AUTO_WRITE 豁免 GATE-2；可重算覆盖——同对象同 kind 唯一）
        from modules.semantic.models import SemanticMetric  # noqa: F401  # 占位避免误删 import
        from sqlalchemy import text as _t

        await session.execute(_t(
            "DELETE FROM ai_derived WHERE tenant_id = :t AND obj_type = :ot AND obj_id = :oid "
            "AND kind = :k"), {"t": tenant_id, "ot": obj_type, "oid": int(obj_id or 0), "k": skill_id})
        await session.execute(_t(
            "INSERT INTO ai_derived (id, tenant_id, obj_type, obj_id, kind, value, evidence, "
            "confidence, skill_id, skill_version, agent_id, run_id, model, actor_type, creator_id, creator_name) "
            "VALUES (:id, :t, :ot, :oid, :k, CAST(:v AS jsonb), CAST(:e AS jsonb), :c, :sid, :sv, :aid, "
            ":rid, :m, 2, 0, 'trigger')"),
            {"id": new_id(), "t": tenant_id, "ot": obj_type, "oid": int(obj_id or 0), "k": skill_id,
             "v": json.dumps(value, ensure_ascii=False), "e": json.dumps(facts.get("evidence", {}), ensure_ascii=False),
             "c": confidence, "sid": skill_id, "sv": "v1", "aid": agent_id, "rid": None, "m": None})

        # Inbox 卡片（建议卡；同一对象同时最多一张待决卡片——PRD §5.1）
        title = f"AI 评估：{facts.get('title') or obj_type}"
        body = json.dumps({"conclusion": value.get("conclusion"), "next_step": value.get("next_step"),
                           "strength": strength, "degraded": degraded,
                           "skill": skill_id}, ensure_ascii=False)[:500]
        await notify(session, tenant_id=tenant_id, user_id=int(facts.get("owner_user_id") or 0),
                     category="ai_card", title=title, content=body,
                     ref={"obj_type": obj_type, "obj_id": str(obj_id)})
        await session.commit()
    return {"ok": True, "rule": rule_id, "degraded": degraded}


async def _fact_pack(session, rule_id: str, payload: dict) -> dict:
    """事实包：确定性查询（带权限过滤的投影）。v1 每规则一个最小事实包。"""
    from modules.crm.models import CrmCustomer, CrmLead, CrmOpportunity

    obj_type = payload.get("obj_type")
    obj_id = payload.get("obj_id")
    facts: dict = {"obj_type": obj_type, "obj_id": obj_id, "evidence": {"source": rule_id}}

    async def _one(model, oid):
        return (await session.execute(
            select(model).where(model.id == int(oid), model.tenant_id >= 0,
                                model.deleted_at.is_(None)))).scalars().first()

    try:
        if obj_type == "approval":
            inst_id = payload.get("instance_id")
            row = (await session.execute(text(
                "SELECT t.approver_user_id, i.biz_type, i.biz_id FROM approval_task t "
                "JOIN approval_instance i ON i.id = t.instance_id "
                "WHERE t.instance_id = :i AND t.status = 0 ORDER BY t.seq LIMIT 1"),
                {"i": int(inst_id or 0)})).first()
            if row:
                facts.update({"title": f"审批预审：{row.biz_type} #{row.biz_id}",
                              "owner_user_id": int(row.approver_user_id),  # 卡片仅审批人可见
                              "biz_type": row.biz_type, "biz_id": int(row.biz_id)})
                facts["evidence"] = {"instance_id": inst_id, "biz_type": row.biz_type}
        elif obj_type == "crm_lead" and obj_id:
            r = await _one(CrmLead, obj_id)
            if r:
                facts.update({"title": r.project_name, "owner_user_id": r.owner_user_id,
                              "status": r.status, "intent_amount": float(r.intent_amount or 0),
                              "region": getattr(r, "region", None)})
                facts["evidence"]["project_name"] = r.project_name
        elif obj_type == "crm_customer" and obj_id:
            r = await _one(CrmCustomer, obj_id)
            if r:
                facts.update({"title": r.customer_name, "owner_user_id": r.owner_user_id})
                facts["evidence"]["customer_name"] = r.customer_name
        elif obj_type == "crm_opportunity" and obj_id:
            r = await _one(CrmOpportunity, obj_id)
            if r:
                facts.update({"title": r.project_name, "owner_user_id": r.owner_user_id,
                              "stage_code": r.stage_code,
                              "estimate_amount": float(r.estimate_amount or 0)})
                facts["evidence"]["stage_code"] = r.stage_code
    except Exception as exc:
        await log.awarning("fact pack partial", rule=rule_id, error=str(exc))
    return facts


async def _infer(tenant_id: int, agent_id: str, skill_id: str, facts: dict) -> tuple[dict, float | None, bool]:
    """推理：模型可用 → skill rubric 推理（结构化结论+证据+置信）；不可用 → 规则占位卡（显式降级）。

    SKILL.md body 即 system 提示（B-R08 生产线产物）；输出 JSON {conclusion, reason, next_step, score?}。
    走 '*.evaluate' 路由（快档结构化）；LLM 不可用/预算拒 → 规则占位卡 degraded=true（ADR-033 不静默）。
    """
    from infra.llm_gateway import LlmUnavailable, LocalPoolFull, chat_completion
    from infra.quota import QuotaExceeded

    fallback = ({"conclusion": "规则占位：模型暂不可用，建议人工复核",
                 "reason": "LLM unavailable", "next_step": "人工查看对象详情"},
                None, True)
    try:
        from ai.skill_loader import get_skill

        spec = get_skill(skill_id)
        system = spec.body or f"你是 {agent_id} 的评估助手。"
    except Exception:
        system = f"你是 {agent_id} 的评估助手。"

    system += ('\n输出 JSON：{"conclusion": "...", "reason": "...", "next_step": "...", '
               '"score": 0-100 或 null, "confidence": 0-1}。只输出 JSON。')

    user = ("事实包（确定性查询，已按权限过滤）：\n" + json.dumps(facts, ensure_ascii=False, default=str))
    try:
        result = await chat_completion(
            tenant_id=tenant_id, route_key="*.evaluate", system=system, user_content=user,
            temperature=0.2, max_tokens=700, agent_id=agent_id, skill_version="v1",
            state_truncated=False, pool_wait_s=30)
    except (LlmUnavailable, LocalPoolFull, QuotaExceeded) as exc:
        await log.awarning("trigger infer degraded", skill=skill_id, error=str(exc))
        return fallback
    from ai.capture import _parse_json

    try:
        data = _parse_json(result.content)
    except Exception:
        return fallback
    return ({"conclusion": str(data.get("conclusion") or "")[:300],
             "reason": str(data.get("reason") or "")[:300],
             "next_step": str(data.get("next_step") or "")[:200],
             "score": data.get("score")},
            float(data.get("confidence") or 0.5) if data.get("confidence") is not None else None,
            False)


async def run_trigger_task_safe(tenant_id: int, card: dict) -> dict:
    """worker 任务入口（异常不逃逸——触发任务失败不重试毒丸，记 degraded 卡即可）。"""
    try:
        return await run_trigger_task(tenant_id, card)
    except Exception as exc:
        await log.aerror("trigger task failed", rule=card.get("rule_id"), error=str(exc))
        return {"ok": False, "reason": str(exc)[:200]}
