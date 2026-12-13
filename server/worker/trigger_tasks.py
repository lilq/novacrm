"""触发任务执行体（B-R02；worker 组装层——同时 import ai 与 modules 的唯一合法位置之一）。

链路：引擎 TaskCard → 事实包（确定性查询，带权限过滤）→ skill 推理（有 SKILL.md 且模型可用）
→ 产出 = **派生层（ai_derived）+ Inbox 卡片**（建议卡，永不直接写业务字段）。

inferred 硬闸（§6.14-4）：strength=inferred 的任务**禁止任何业务写入**——执行体只调 READ 面
（事实包）与派生层写入；G1-2 用例断言 inferred 任务的业务写 = 0。
"""
from __future__ import annotations

import hashlib
import json
import os
import re

from sqlalchemy import select, text

from infra.db import tenant_session
from infra.log import get_logger
from infra.snowflake import new_id
from infra.model_call import call_model

log = get_logger("trigger.task")

# V3-P0-2 调查式评估：低置信时允许调查的 skill（只读；不在白名单不调查，避免无谓延迟）
INVESTIGATE_SKILLS = frozenset({
    "lead.evaluate", "opp.evaluate", "approval.pre_review",
    "bid.parse_checklist", "customer.profile",
})
INVESTIGATE_CONFIDENCE = 0.72


async def run_trigger_task(tenant_id: int, card: dict) -> dict:
    """触发任务执行：事实包 → 推理 → 派生层 + 卡片。card 由引擎 match() 产出。"""
    from ai.policy.kernel import Effect, declare_effect

    rule_id = card["rule_id"]
    agent_id = card["agent_id"]
    skill_id = card["skill_id"]
    strength = card["strength"]
    payload = card.get("payload") or {}

    # AI_DESIGN §4.2〔AI31〕判点二：已在队列中的 TaskCard 在执行前同样过 kill switch，
    # 否则管理端止血后排队任务仍会继续调模型（止血存在窗口）。
    from ai.gateway import KillSwitchActive, check_kill_switch
    from modules.identity.service import is_flag_on

    async def _flag_checker(t, key):
        return await is_flag_on(t, key)

    try:
        await check_kill_switch(_flag_checker, tenant_id=tenant_id)
    except KillSwitchActive:
        return {"ok": False, "reason": "KILL.RUNNING", "rule": rule_id}

    # inferred 硬闸：触发任务永远声明 READ（评估/建议面）——即便 skill 的 max_effect 更高，
    # 触发通道压为 READ（提案类产出走人工入口，不自动写业务字段）
    decision = declare_effect(f"trigger.{skill_id}", Effect.READ)
    if not decision.allowed:
        return {"ok": False, "reason": decision.reason}

    # B-G03：每次触发一个 run span 导出 OTLP→Langfuse（问题清单 B-P0-4——「每次触发 start span，
    # 链到触发事件源」）；run_span 会把当前 span 放进 ContextVar，网关发起的 LLM 调用自动继承
    # 同一 trace 并挂为子 span（不再出现「触发 trace 与 LLM trace 各一条」）
    from infra.otel import mark_span_error, run_span, run_span_attributes

    async with run_span("trigger.task", run_span_attributes(
        tenant_id=int(tenant_id), agent_id=agent_id, skill_id=skill_id,
        trigger="trigger", effect="READ", taint=0, data_class_max=2,
        queue_tier="standard", env=os.environ.get("NOVA_ENV", "dev"),
        rule_id=rule_id, strength=strength,
        event=str(card.get("event") or payload.get("event") or ""),
    )) as span:
        try:
            return await _run_trigger_task_inner(tenant_id, card, span)
        except Exception as exc:
            mark_span_error(span, exc)
            raise


async def _run_trigger_task_inner(tenant_id: int, card: dict, span) -> dict:
    """触发任务主体（span 由 run_trigger_task 包裹——拆函数避免主体整体缩进）。"""
    from modules.notification.service import notify

    rule_id = card["rule_id"]
    agent_id = card["agent_id"]
    skill_id = card["skill_id"]
    strength = card["strength"]
    payload = card.get("payload") or {}
    # skill 版本/执行档：observe = 影子档（判定链全跑；业务写只落 ai_observed_action）。
    # READ 技能没有业务写，观察行仍记录（G4 对比报告需要），建议卡照常产出。
    async with tenant_session(tenant_id, **{"app.trigger_task": 1}) as session:
        from ai.skill_registry import SkillNotAvailable, try_resolve_skill

        try:
            skill_spec = await try_resolve_skill(session, tenant_id, skill_id, agent_id=agent_id)
        except SkillNotAvailable as exc:  # W3：隔离/租户关闭/无 active → 本次触发不跑
            await log.awarning("trigger skill unavailable", skill=skill_id, code=exc.code)
            return {"ok": False, "reason": exc.code, "skill": skill_id}
        skill_version = skill_spec.version if skill_spec else "unknown"
        facts = await _fact_pack(session, rule_id, payload, tenant_id)
        facts_ok = bool(facts.get("_complete"))
        if not facts_ok:
            # 事实包不完整 → 不调模型（AI_DESIGN §3.6：缺前提的结论宁可不出）。
            # 仍走下面的 observe/派生层/卡片路径，产出显式降级的规则占位卡。
            await log.awarning("trigger fact pack incomplete — inference skipped",
                               rule=rule_id, obj_type=facts.get("obj_type"),
                               obj_id=facts.get("obj_id"))
        # B-P0-1/B-R05 答案层消费：审批预审的先例 RAG（kb.precedent）——以**审批人投影**读取，
        # 检索命中经 kb.answer 合成带引用摘要进事实包（推理带证据，卡片可回指先例原文）
        if facts_ok and skill_id == "approval.pre_review" and facts.get("owner_user_id"):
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
        # B-W06 记忆消费面扩面（2026-11-28 核查补缺，第 3 处）：评估类 skill 推理前按
        # owner 投影检索对象锚定记忆——软知识单独段落进事实包（memories 键），仅供脉络参考；
        # 锚点预鉴权由 memory.service 承担（〔MM2〕/〔MM10〕记忆不参与授权）。失败降级不阻断。
        if facts_ok and skill_id != "contract.clause_screen" and facts.get("owner_user_id"):
            try:
                from modules.identity.service import PrincipalContext as _PC
                from modules.memory.service import search as _mem_search

                _anchor = {"crm_customer": "customer", "crm_opportunity": "project",
                           "crm_lead": "project"}.get(str(facts.get("obj_type") or ""))
                if _anchor and facts.get("obj_id"):
                    _p = _PC(user_id=int(facts["owner_user_id"]), sid="trigger", tenant_id=tenant_id,
                             membership_id=0)
                    # include_user=False：事实包会进入评估产物，不得混入成员本人的 user scope 记忆
                    _mem = await _mem_search(session, p=_p,
                                             anchors=[{"type": _anchor, "id": str(facts["obj_id"])}],
                                             query="历史沟通 注意事项 承诺 风险", k=3, include_user=False)
                    if _mem:
                        facts["memories"] = [{"content": str(m.get("value_text") or "")[:200],
                                              "memory_id": str(m.get("id") or "")} for m in _mem[:3]]
            except Exception as exc:  # 记忆消费失败 → 评估仍基于确定性事实包（降级不静默在日志面）
                await log.awarning("trigger memory context degraded", skill=skill_id, error=str(exc))
        # 释放数据库连接后再做 LLM/文档解析：此前事务一直持有到推理结束，LLM 慢调用（最长
        # 120s）会把连接池占满；只读事实包先提交不影响后续写（RLS GUC 由 after_begin 重绑）。
        await session.commit()
        # D-03「合同附件上传 → 条款初筛」专用执行分支：拉附件文本 → docparse → 条款初筛（RAG+词表）
        meta: dict = {}
        # V3-P0-4：轨迹步骤（agent_runs.tool_calls）——纯 LLM 决策也记一步，
        # 使「轨迹覆盖率」反映真实运行而不是只覆盖多工具场景。P0-2 的调查步骤在此追加。
        trajectory: list[dict] = []
        investigated = False
        if skill_id == "contract.clause_screen":
            value, confidence, degraded = await _contract_screen_task(
                session, tenant_id, facts, int(payload.get("file_id") or 0))
            trajectory.append({"tool": "docparse.screen_contract_clauses", "ok": not degraded,
                               "n": 1, "ms": None,
                               "error": None if not degraded else "screen_degraded"})
        elif not facts_ok:
            value = {"conclusion": "规则占位：事实包不完整，建议人工复核",
                     "reason": f"fact_pack_incomplete（rule={rule_id}）",
                     "next_step": "人工查看对象详情；若对象已删除可忽略本卡"}
            confidence, degraded = None, True
            meta = {"degraded_reason": "fact_pack_incomplete"}
            trajectory.append({"tool": "fact_pack", "ok": False, "n": 0, "ms": None,
                               "error": "fact_pack_incomplete"})
        else:
            value, confidence, degraded, meta = await _infer(
                tenant_id, agent_id, skill_id, facts, skill_spec=skill_spec)
            trajectory.append({"tool": "llm.evaluate", "ok": not degraded, "n": 1,
                               "ms": meta.get("latency_ms"),
                               "error": (meta.get("degraded_reason") or "LLM unavailable") if degraded else None,
                               "model": meta.get("model")})
            # V3-P0-2：低置信 → 只读调查（记忆/知识）→ 复评；有界且失败保留首轮
            if (not degraded and confidence is not None
                    and float(confidence) < INVESTIGATE_CONFIDENCE
                    and skill_id in INVESTIGATE_SKILLS):
                value, confidence, degraded, meta, inv_steps, _inv = await _investigate(
                    session, tenant_id=tenant_id, agent_id=agent_id, skill_id=skill_id,
                    facts=facts, skill_spec=skill_spec, first_value=value,
                    first_confidence=confidence, first_meta=meta)
                trajectory.extend(inv_steps)
                investigated = True
        obj_type, obj_id = facts.get("obj_type", "unknown"), facts.get("obj_id", 0)
        span.set_attribute("novacrm.degraded", bool(degraded))
        span.set_attribute("novacrm.obj_type", str(obj_type))
        # 运行记账（AI_DESIGN §10.1：每次 AI 运行入 agent_runs，供回放/成本归因）
        from ai.ledger import AgentRun as _AgentRun
        from ai.team.board import link_board_run
        run_id = new_id()
        await link_board_run(session, tenant_id=tenant_id, card=card, run_id=run_id)
        session.add(_AgentRun(
            id=run_id, tenant_id=tenant_id, agent_id=agent_id, skill=skill_id,
            skill_version=skill_version, trace_id=meta.get("trace_id"),
            trigger="trigger", queue_class=(skill_spec.queue_class if skill_spec else "standard"),
            status=2 if degraded else 1, turns=2 if investigated else 1,
            tokens_in=int(meta.get("tokens_in") or 0), tokens_out=int(meta.get("tokens_out") or 0),
            model=meta.get("model"), endpoint_id=meta.get("endpoint_id"),
            latency_ms=meta.get("latency_ms"), first_token_ms=meta.get("first_token_ms"),
            degraded=bool(degraded),
            error=(meta.get("degraded_reason") or "LLM unavailable") if degraded else None,
            tool_calls=trajectory, creator_id=0, creator_name="trigger"))
        await session.flush()
        span.set_attribute("novacrm.run_id", str(run_id))
        span.set_attribute("novacrm.turns", 2 if investigated else 1)
        span.set_attribute("novacrm.investigation_rounds", 1 if investigated else 0)
        span.set_attribute("novacrm.tool_calls", len(trajectory))
        span.set_attribute("novacrm.confidence",
                           float(confidence) if confidence is not None else -1.0)

        # observe 影子档（SKILLS §7.4）：判定链/推理全跑，业务写只落 ai_observed_action。
        # 当前 observe 技能均为 READ（无业务写）——仍记录观察行供 G4 对比，建议卡照常产出；
        # 若未来出现写侧 observe 技能，则跳过派生层/卡片，保证「零业务副作用」。
        observe = skill_spec is not None and skill_spec.execution_mode == "observe"
        if observe:
            from ai.ledger import AiObservedAction

            session.add(AiObservedAction(
                id=new_id(), tenant_id=tenant_id, agent_id=agent_id, skill=skill_id,
                skill_version=skill_version, op=f"trigger.{skill_id}",
                intended_effect=skill_spec.max_effect, effect_decided="READ",
                args_digest=hashlib.sha256(json.dumps(
                    {"rule": rule_id, "obj_type": obj_type, "obj_id": str(obj_id),
                     "conclusion": value.get("conclusion")}, ensure_ascii=False,
                    default=str).encode()).hexdigest()[:32],
                args_sample={"rule_id": rule_id, "obj_type": obj_type, "obj_id": str(obj_id),
                             "conclusion": value.get("conclusion")},
                would_require_plan=skill_spec.max_effect != "READ"))
            if skill_spec.max_effect != "READ":
                await session.commit()
                return {"ok": True, "rule": rule_id, "degraded": degraded, "observed": True}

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
             "c": confidence, "sid": skill_id, "sv": skill_version, "aid": agent_id,
             "rid": run_id, "m": meta.get("model")})

        # Inbox 卡片（建议卡；同一对象同时最多一张待决卡片——PRD §5.1）
        title = f"AI 评估：{facts.get('title') or obj_type}"
        inv = value.get("investigation") if isinstance(value.get("investigation"), dict) else None
        body = json.dumps({"conclusion": value.get("conclusion"), "next_step": value.get("next_step"),
                           "strength": strength, "degraded": degraded,
                           "skill": skill_id, "run_id": str(run_id),
                           "model": meta.get("model"), "confidence": confidence,
                           "investigation": ({k: inv.get(k) for k in
                                              ("rounds", "used", "confidence_before",
                                               "confidence_after", "degraded")} if inv else None),
                           }, ensure_ascii=False)[:500]
        await notify(session, tenant_id=tenant_id, user_id=int(facts.get("owner_user_id") or 0),
                     category="ai_card", title=title, content=body,
                     ref={"obj_type": obj_type, "obj_id": str(obj_id)})
        await session.commit()
    return {"ok": True, "rule": rule_id, "degraded": degraded, "observed": observe}


async def _fact_pack(session, rule_id: str, payload: dict, tenant_id: int = 0) -> dict:
    """事实包：确定性查询（带租户过滤的投影）。v1 每规则一个最小事实包。

    `_complete=True` 表示已装配到可推理的事实；对象不存在/查询失败/事件无分支时保持 False，
    执行体据此 fail-closed 出规则占位卡——**禁止把空事实包喂给模型**（AI_DESIGN §3.6：
    缺前提的结论宁可不出，也不让模型凭空编造）。
    """
    from datetime import UTC, datetime, timedelta

    from modules.crm.models import CrmCustomer, CrmLead, CrmOpportunity, CrmTask

    obj_type = payload.get("obj_type")
    obj_id = payload.get("obj_id")
    # 事件源 payload 归一：部分业务事件只带 opp_id/task_id（手动阶段推进/任务完成），
    # 此前按 obj_type/obj_id 取值会让 A3/A5 的评估拿到空事实（AI 盲跑）。
    if obj_type is None:
        if payload.get("opp_id"):
            obj_type, obj_id = "crm_opportunity", payload.get("opp_id")
        elif payload.get("task_id"):
            obj_type, obj_id = "crm_task", payload.get("task_id")
        elif payload.get("request_id"):
            obj_type, obj_id = "bid_request", payload.get("request_id")
    try:
        obj_id_int = int(obj_id) if obj_id not in (None, "") else 0
    except (TypeError, ValueError):
        obj_id_int = 0
    facts: dict = {"obj_type": obj_type, "obj_id": obj_id_int,
                   "evidence": {"source": rule_id}, "_complete": False}

    def _done() -> None:
        facts["_complete"] = True

    async def _one(model, oid):
        if not oid:
            return None
        return (await session.execute(
            select(model).where(model.id == int(oid), model.tenant_id == tenant_id,
                                model.deleted_at.is_(None)))).scalars().first()

    try:
        if obj_type == "approval":
            inst_id = payload.get("instance_id")
            row = (await session.execute(text(
                "SELECT t.approver_user_id, i.biz_type, i.biz_id, i.submitter_id, u.realname AS submitter_name "
                "FROM approval_task t JOIN approval_instance i ON i.id = t.instance_id "
                "LEFT JOIN sys_user u ON u.id = i.submitter_id "
                "WHERE t.instance_id = :i AND t.status = 0 ORDER BY t.seq LIMIT 1"),
                {"i": int(inst_id or 0)})).first()
            if row:
                biz_type, biz_id = row.biz_type, int(row.biz_id)
                facts.update({"title": f"审批预审：{biz_type} #{biz_id}",
                              "owner_user_id": int(row.approver_user_id),  # 卡片仅审批人可见
                              "submitter_id": int(row.submitter_id or 0),
                              "submitter_name": row.submitter_name,
                              "biz_type": biz_type, "biz_id": biz_id})
                # 单据关键要素投影（AI_DESIGN §5 A6：合同/回款/审批投影读取）——
                # 只给审批人本来就能看到的最小字段，金额/日期/关联对象用于完整性/一致性预审。
                document: dict = {}
                if biz_type == "contract":
                    d = (await session.execute(text(
                        "SELECT name, money, sign_date, start_time, end_time, payment_type, "
                        "       lifecycle_status, check_status, opp_id, customer_id, received_money "
                        "FROM crm_contract WHERE tenant_id = :t AND id = :i"),
                        {"t": tenant_id, "i": biz_id})).mappings().first()
                    if d:
                        document = {"contract_name": d["name"], "money": float(d["money"] or 0),
                                    "sign_date": str(d["sign_date"]) if d["sign_date"] else None,
                                    "start_time": str(d["start_time"]) if d["start_time"] else None,
                                    "end_time": str(d["end_time"]) if d["end_time"] else None,
                                    "payment_type": d["payment_type"],
                                    "lifecycle_status": d["lifecycle_status"],
                                    "received_money": float(d["received_money"] or 0),
                                    "opp_id": str(d["opp_id"]), "customer_id": str(d["customer_id"])}
                elif biz_type == "receivables":
                    d = (await session.execute(text(
                        "SELECT money, return_time, return_type, check_status, contract_id "
                        "FROM crm_receivables WHERE tenant_id = :t AND id = :i"),
                        {"t": tenant_id, "i": biz_id})).mappings().first()
                    if d:
                        document = {"receivables_money": float(d["money"] or 0),
                                    "return_time": str(d["return_time"]) if d["return_time"] else None,
                                    "return_type": d["return_type"], "contract_id": str(d["contract_id"])}
                        c = (await session.execute(text(
                            "SELECT name, money FROM crm_contract WHERE tenant_id = :t AND id = :cid"),
                            {"t": tenant_id, "cid": d["contract_id"]})).mappings().first()
                        if c:
                            document.update({"contract_name": c["name"],
                                             "contract_money": float(c["money"] or 0)})
                elif biz_type == "target_review":
                    d = (await session.execute(text(
                        "SELECT period, dimension, amount, owner_type, owner_id, status "
                        "FROM perf_target WHERE tenant_id = :t AND id = :i"),
                        {"t": tenant_id, "i": biz_id})).mappings().first()
                    if d:
                        document = {"period": d["period"], "dimension": d["dimension"],
                                    "amount": float(d["amount"] or 0), "owner_type": d["owner_type"],
                                    "owner_id": str(d["owner_id"]), "status": d["status"]}
                facts["document"] = document
                facts["evidence"] = {"instance_id": inst_id, "biz_type": biz_type,
                                     "biz_id": biz_id}
                _done()
        elif obj_type == "crm_lead" and obj_id_int:
            r = await _one(CrmLead, obj_id_int)
            if r:
                facts.update({"title": r.project_name, "owner_user_id": r.owner_user_id,
                              "status": r.status, "intent_amount": float(r.intent_amount or 0),
                              "region": getattr(r, "region", None),
                              "tender_code": r.tender_code,
                              "last_time": str(r.last_time) if r.last_time else None})
                facts["evidence"]["project_name"] = r.project_name
                # A1「评估与去重建议」：候选由既有确定性口径召回（招标编号精确 + 项目名前缀），
                # 是否同一项目/客户由模型判断（判断归模型），永不自动合并（合并执行属人工）。
                cands: list[dict] = []
                pn = str(r.project_name or "")
                try:
                    lead_rows = (await session.execute(text(
                        "SELECT id, project_name, tender_code, owner_user_id, status FROM crm_lead "
                        "WHERE tenant_id = :t AND id <> :i AND deleted_at IS NULL "
                        "AND ((CAST(:tc AS varchar) IS NOT NULL AND tender_code = :tc) "
                        "     OR (:pn <> '' AND project_name LIKE :p)) LIMIT 5"),
                        {"t": tenant_id, "i": obj_id_int, "tc": r.tender_code or None,
                         "pn": pn, "p": f"%{pn[:8]}%"})).mappings().all()
                    cands += [{"source": "crm_lead", "id": str(c["id"]),
                               "project_name": c["project_name"], "tender_code": c["tender_code"],
                               "owner_user_id": str(c["owner_user_id"] or ""),
                               "status": c["status"]} for c in lead_rows]
                    opp_rows = (await session.execute(text(
                        "SELECT id, project_name, tender_code, owner_user_id, stage_code "
                        "FROM crm_opportunity WHERE tenant_id = :t AND deleted_at IS NULL "
                        "AND ((CAST(:tc AS varchar) IS NOT NULL AND tender_code = :tc) "
                        "     OR (:pn <> '' AND project_name LIKE :p)) LIMIT 5"),
                        {"t": tenant_id, "tc": r.tender_code or None,
                         "pn": pn, "p": f"%{pn[:8]}%"})).mappings().all()
                    cands += [{"source": "crm_opportunity", "id": str(c["id"]),
                               "project_name": c["project_name"], "tender_code": c["tender_code"],
                               "owner_user_id": str(c["owner_user_id"] or ""),
                               "stage_code": c["stage_code"]} for c in opp_rows]
                except Exception as exc:  # 查重候选失败不阻断评估（仅少一个判断维度，日志留痕）
                    await log.awarning("lead duplicate candidates failed", lead=obj_id_int,
                                       error=str(exc))
                facts["duplicate_candidates"] = cands[:8]
                facts["evidence"]["duplicate_candidates"] = len(cands)
                _done()
        elif obj_type == "crm_customer" and obj_id_int:
            r = await _one(CrmCustomer, obj_id_int)
            if r:
                facts.update({"title": r.customer_name, "owner_user_id": r.owner_user_id,
                              "region": getattr(r, "region", None),
                              "deal_status": getattr(r, "deal_status", None)})
                facts["evidence"]["customer_name"] = r.customer_name
                _done()
        elif obj_type == "crm_opportunity" and obj_id_int:
            r = await _one(CrmOpportunity, obj_id_int)
            if r:
                cust_name = (await session.execute(
                    select(CrmCustomer.customer_name).where(
                        CrmCustomer.id == r.customer_id,
                        CrmCustomer.tenant_id == tenant_id))).scalar_one_or_none()
                facts.update({
                    "title": r.project_name, "owner_user_id": r.owner_user_id,
                    "customer_id": r.customer_id, "customer_name": cust_name,
                    "stage_code": r.stage_code, "win_rate": r.win_rate,
                    "estimate_amount": float(r.estimate_amount or 0),
                    "estimate_bid_date": str(r.estimate_bid_date) if r.estimate_bid_date else None,
                    "tender_code": r.tender_code, "end_type": r.end_type,
                    "close_reason_code": r.close_reason_code, "end_reason": r.end_reason,
                    "last_time": str(r.last_time) if r.last_time else None,
                })
                facts["evidence"].update({"stage_code": r.stage_code,
                                          "customer_name": cust_name})
                _done()
        elif obj_type == "crm_task" and obj_id_int:
            r = await _one(CrmTask, obj_id_int)
            if r:
                facts.update({"title": f"任务复盘：{r.title}", "owner_user_id": r.owner_user_id,
                              "task_title": r.title, "status": r.status,
                              "deadline": str(r.deadline) if r.deadline else None,
                              "completed_at": str(r.completed_at) if r.completed_at else None,
                              "complete_note": (r.complete_note or "")[:500],
                              "related": r.related,
                              "signal": {"type": "task_completed", "obj": "crm_task",
                                         "threshold": "任务完成", "current": "已完成",
                                         "title": r.title}})
                facts["evidence"]["task_title"] = r.title
                _done()
        elif obj_type == "perf_target" and obj_id_int:
            # D-03 #9：目标进度落后（规则命中 → A7 解读）。实际值由 perf 模块计算（〔R3〕）。
            from modules.perf.models import PerfTarget
            from modules.perf.service import DIMENSIONS, actual_value, period_range

            r = await _one(PerfTarget, obj_id_int)
            if r:
                actual = await actual_value(session, tenant_id, r.period, r.dimension,
                                            r.owner_type, r.owner_id)
                try:
                    start, end = period_range(r.period)
                    total_days = max((end - start).days, 1)
                    elapsed = min(max((datetime.now(UTC).date() - start).days / total_days, 0.0), 1.0)
                except Exception:  # 周期格式异常不阻断解读，时间进度按 0 处理并留痕
                    elapsed = 0.0
                target = float(r.amount or 0)
                expected = round(target * elapsed * 0.8, 2)
                rate = round(float(actual) / target, 2) if target else None
                label = DIMENSIONS.get(r.dimension, str(r.dimension))
                facts.update({
                    "title": f"目标落后：{label} {r.period}",
                    # 个人目标通知本人；部门/子公司目标无单一负责人 → 由运营侧人工查看
                    "owner_user_id": r.owner_id if r.owner_type == 5 else 0,
                    "kind": "target_behind", "period": r.period, "dimension": label,
                    "target_amount": target, "actual_amount": float(actual),
                    "expected_amount": expected, "rate": rate,
                    "signal": {"type": "target_behind", "obj": "perf_target",
                               "threshold": expected, "current": float(actual),
                               "target": target, "period": r.period, "dimension": label},
                })
                facts["evidence"].update({"period": r.period, "dimension": label,
                                          "actual": float(actual)})
                _done()
        elif obj_type == "crm_receivables_plan" and obj_id_int:
            # D-03 #10：回款计划逾期（规则命中 → A3 预警 + 催收建议）。
            row = (await session.execute(text(
                "SELECT rp.id, rp.contract_id, rp.period_no, rp.money, rp.return_date, rp.status, "
                "       c.opp_id, c.name AS contract_name, o.owner_user_id, cu.customer_name "
                "FROM crm_receivables_plan rp "
                "LEFT JOIN crm_contract c ON c.id = rp.contract_id "
                "LEFT JOIN crm_opportunity o ON o.id = c.opp_id "
                "LEFT JOIN crm_customer cu ON cu.id = o.customer_id "
                "WHERE rp.tenant_id = :t AND rp.id = :i AND rp.deleted_at IS NULL"),
                {"t": tenant_id, "i": obj_id_int})).mappings().first()
            if row:
                due = row["return_date"]
                if due is not None and due.tzinfo is None:
                    due = due.replace(tzinfo=UTC)
                overdue_days = max((datetime.now(UTC) - due).days, 0) if due else 0
                title = f"回款逾期：{row['customer_name'] or row['contract_name'] or '合同'} 第{row['period_no']}期"
                facts.update({
                    "title": title, "owner_user_id": int(row["owner_user_id"] or 0),
                    "contract_id": str(row["contract_id"]), "opp_id": str(row["opp_id"] or ""),
                    "contract_name": row["contract_name"], "customer_name": row["customer_name"],
                    "period_no": int(row["period_no"] or 0), "money": float(row["money"] or 0),
                    "return_date": str(due) if due else None, "overdue_days": overdue_days,
                    "signal": {"type": "receivable_overdue", "obj": "crm_receivables_plan",
                               "threshold": str(due) if due else None,
                               "current": f"逾期 {overdue_days} 天",
                               "money": float(row["money"] or 0)},
                })
                facts["evidence"].update({"contract_id": str(row["contract_id"]),
                                          "overdue_days": overdue_days})
                _done()
        elif obj_type == "qualify" and obj_id_int:
            # D-03 #11：资质到期（规则命中 → A5 预警 + 续证材料清单）。
            from modules.bid.models import Qualify

            r = await _one(Qualify, obj_id_int)
            if r:
                expired_at = r.expired_at
                if expired_at is not None and expired_at.tzinfo is None:
                    expired_at = expired_at.replace(tzinfo=UTC)
                days_left = (expired_at - datetime.now(UTC)).days if expired_at else 0
                facts.update({
                    "title": f"资质到期：{r.name}", "owner_user_id": int(r.creator_id or 0),
                    "qualify_id": str(r.id), "name": r.name, "cert_type": r.cert_type,
                    "cert_level": r.cert_level, "issuer": r.issuer, "cert_no": r.cert_no,
                    "expired_at": str(expired_at) if expired_at else None,
                    "days_left": days_left,
                    "signal": {"type": "qualify_expiry", "obj": "qualify",
                               "threshold": "到期日 60/30 天预警",
                               "current": f"剩余 {days_left} 天",
                               "expired_at": str(expired_at) if expired_at else None},
                })
                facts["evidence"].update({"cert_no": r.cert_no, "days_left": days_left})
                _done()
        elif obj_type == "bid_request" and obj_id_int:
            # PRD #14：投标申请受理 → A5 招标文件解析/checklist。
            from modules.bid.models import BidRequest

            r = await _one(BidRequest, obj_id_int)
            if r:
                opp = await _one(CrmOpportunity, r.opp_id) if r.opp_id else None
                facts.update({
                    "title": f"投标解析：{r.tender_name}", "owner_user_id": int(r.tender_dept_head_id or 0),
                    "bid_request_id": str(r.id), "tender_name": r.tender_name,
                    "tender_code": r.tender_code, "opp_id": str(r.opp_id or ""),
                    "status": r.status, "required_time": str(r.required_time) if r.required_time else None,
                    "assignees": r.assignees or [], "parse_low_confidence": r.parse_low_confidence,
                    "tender_extract": r.tender_extract or {},
                    "project_name": opp.project_name if opp else None,
                    "estimate_amount": float(opp.estimate_amount or 0) if opp else 0,
                    "estimate_bid_date": str(opp.estimate_bid_date)
                    if opp and opp.estimate_bid_date else None,
                })
                facts["evidence"].update({"bid_request_id": str(r.id),
                                          "tender_code": r.tender_code})
                _done()
        elif rule_id == "lead.established":  # D-01 A2 立项管道（撞单→关联→补全——事实由规则查好）
            t = tenant_id
            lead_id = payload.get("obj_id") or payload.get("lead_id")
            opp_id = payload.get("opportunity_id")
            lead_row = (await session.execute(text(
                "SELECT project_name, customer_id, intent_amount FROM crm_lead "
                "WHERE tenant_id = :t AND id = :lid AND deleted_at IS NULL"),
                {"t": t, "lid": int(lead_id or 0)})).mappings().first()
            facts["kind"] = "establish_pipeline"
            if lead_row:
                facts["title"] = f"立项跟进：{lead_row['project_name']}"
                facts["owner_user_id"] = payload.get("owner_user_id") or 0
                # 撞单校验（确定性）：同租户相似项目名（排除自身商机）——ilike 前缀匹配
                pn = str(lead_row["project_name"] or "")
                dup_rows = (await session.execute(text(
                    "SELECT id, project_name, customer_id FROM crm_opportunity "
                    "WHERE tenant_id = :t AND deleted_at IS NULL AND id <> :oid "
                    "AND (project_name LIKE :p1 OR :pn LIKE '%' || project_name || '%') LIMIT 5"),
                    {"t": t, "oid": int(opp_id or 0), "p1": f"%{pn[:8]}%", "pn": pn})).mappings().all()
                facts["dup_candidates"] = [{"opp_id": str(r["id"]), "project_name": r["project_name"]}
                                           for r in dup_rows]
                # 关联候选：客户名相似的既有客户（同租户）
                cust_name = str(payload.get("customer_name") or "")
                if cust_name:
                    rel = (await session.execute(text(
                        "SELECT id, customer_name FROM crm_customer WHERE tenant_id = :t "
                        "AND deleted_at IS NULL AND customer_name LIKE :p LIMIT 5"),
                        {"t": t, "p": f"%{cust_name[:6]}%"})).mappings().all()
                    facts["related_customers"] = [{"customer_id": str(r["id"]), "customer_name": r["customer_name"]}
                                                  for r in rel]
                # 缺失字段检测（代码）：联系人电话 / 意向金额 / 预计投标时间
                missing = []
                if not lead_row["intent_amount"]:
                    missing.append("意向金额")
                opp_row = (await session.execute(text(
                    "SELECT estimate_bid_date FROM crm_opportunity WHERE tenant_id = :t AND id = :oid"),
                    {"t": t, "oid": int(opp_id or 0)})).mappings().first()
                if opp_row and not opp_row["estimate_bid_date"]:
                    missing.append("预计投标时间")
                contact_row = (await session.execute(text(
                    "SELECT mobile FROM crm_contact WHERE tenant_id = :t AND customer_id = :cid "
                    "AND deleted_at IS NULL LIMIT 1"),
                    {"t": t, "cid": int(lead_row["customer_id"] or 0)})).mappings().first()
                if not contact_row or not contact_row["mobile"]:
                    missing.append("联系人电话")
                facts["missing_fields"] = missing
                facts["evidence"].update({"dup_count": len(dup_rows), "missing": missing})
                _done()
        elif rule_id == "task.daily_prep":  # D-03 #5：今日备料（系统聚合——排序归模型〔§5.0〕）
            rows = (await session.execute(text(
                "SELECT count(*) FILTER (WHERE status = 0 AND deadline::date = now()::date) AS due_today, "
                "count(*) FILTER (WHERE status = 0 AND deadline < now()) AS overdue "
                "FROM crm_task WHERE tenant_id = :t AND deleted_at IS NULL"),
                {"t": tenant_id})).mappings().first()
            due_rows = (await session.execute(text(
                "SELECT title FROM crm_task WHERE tenant_id = :t AND status = 0 "
                "AND deadline::date = now()::date AND deleted_at IS NULL ORDER BY deadline LIMIT 5"),
                {"t": tenant_id})).scalars().all()
            facts.update({"kind": "daily_prep",
                          "tasks_due_today": {"count": int(rows.due_today or 0), "titles": list(due_rows)},
                          "tasks_overdue": {"count": int(rows.overdue or 0), "titles": []},
                          "bids_closing_7d": {"count": 0, "titles": []},
                          "approvals_pending": 0})
            facts["evidence"]["due_today"] = int(rows.due_today or 0)
            _done()
        elif rule_id == "report.weekly_mon":  # D-03 #17：经营周报（周度聚合，环比由代码算——模型不计算）
            t = tenant_id

            async def _week(sql_from, days=7):
                r = (await session.execute(text(sql_from), {"t": t, "d": days})).scalar()
                return int(r or 0)

            cur = {"leads_new": await _week("SELECT count(*) FROM crm_lead WHERE tenant_id=:t AND gmt_create_time >= now() - :d * interval '1 day'"),
                   "opps_new": await _week("SELECT count(*) FROM crm_opportunity WHERE tenant_id=:t AND gmt_create_time >= now() - :d * interval '1 day' AND deleted_at IS NULL"),
                   "opps_won": await _week("SELECT count(*) FROM crm_opportunity WHERE tenant_id=:t AND stage_code='won' AND gmt_modify_time >= now() - :d * interval '1 day' AND deleted_at IS NULL"),
                   "contracts_new": await _week("SELECT count(*) FROM crm_contract WHERE tenant_id=:t AND gmt_create_time >= now() - :d * interval '1 day' AND deleted_at IS NULL")}
            # P1-10：上一周期（14 天前至 7 天前）与本周同口径逐指标查——周报五指标全部有真实
            # this/last/change（此前 opps_won/contracts/receivable 写死 0/None，模型据此输出错误经营结论）
            async def _prev(sql_body: str) -> int:
                r = (await session.execute(text(
                    f"SELECT {sql_body} AND gmt_create_time >= now() - interval '14 days' "
                    "AND gmt_create_time < now() - interval '7 days'"), {"t": t})).scalar()
                return int(r or 0)

            leads_prev = await _prev("count(*) FROM crm_lead WHERE tenant_id=:t")
            opps_prev = await _prev("count(*) FROM crm_opportunity WHERE tenant_id=:t AND deleted_at IS NULL")
            # 赢单的事件时间是 gmt_modify_time（阶段推进时点）而非创建时间——单独写上界
            opps_won_prev = int((await session.execute(text(
                "SELECT count(*) FROM crm_opportunity WHERE tenant_id=:t AND stage_code='won' AND deleted_at IS NULL "
                "AND gmt_modify_time >= now() - interval '14 days' AND gmt_modify_time < now() - interval '7 days'"),
                {"t": t})).scalar() or 0)
            contracts_prev = await _prev("count(*) FROM crm_contract WHERE tenant_id=:t AND deleted_at IS NULL")
            recv_this = (await session.execute(text(
                "SELECT COALESCE(sum(money), 0) FROM crm_receivables WHERE tenant_id=:t AND check_status=2 "
                "AND deleted_at IS NULL AND gmt_create_time >= now() - interval '7 days'"), {"t": t})).scalar()
            recv_prev = (await session.execute(text(
                "SELECT COALESCE(sum(money), 0) FROM crm_receivables WHERE tenant_id=:t AND check_status=2 "
                "AND deleted_at IS NULL AND gmt_create_time >= now() - interval '14 days' "
                "AND gmt_create_time < now() - interval '7 days'"), {"t": t})).scalar()

            def _change(this_v, last_v) -> float | None:
                """环比：last=0 且 this=0 → None（无变化可讲）；last=0 且 this>0 → 1.0（从无到有）。"""
                if not last_v:
                    return None if not this_v else 1.0
                return round((this_v - last_v) / last_v, 2)

            facts.update({"kind": "weekly_report",
                          "leads_new": {"this": cur["leads_new"], "last": leads_prev,
                                        "change": _change(cur["leads_new"], leads_prev)},
                          "opps_new": {"this": cur["opps_new"], "last": opps_prev,
                                       "change": _change(cur["opps_new"], opps_prev)},
                          "opps_won": {"this": cur["opps_won"], "last": opps_won_prev,
                                       "change": _change(cur["opps_won"], opps_won_prev)},
                          "contracts_new": {"this": cur["contracts_new"], "last": contracts_prev,
                                            "change": _change(cur["contracts_new"], contracts_prev)},
                          "receivable_sum": {"this": float(recv_this or 0), "last": float(recv_prev or 0),
                                             "change": _change(float(recv_this or 0), float(recv_prev or 0))}})
            facts["evidence"]["leads_new"] = cur["leads_new"]
            _done()
        elif rule_id in ("intel.daily_scan", "collection.fetch_done"):
            # D-02 A4 信号扫描 / PRD #12 采集源抓取完成：池内条目 → 竞对画像素材。
            t = tenant_id
            source_id = payload.get("source_id")
            where = ("i.tenant_id = :t AND i.pool_status = 'pooled' AND i.deleted_at IS NULL "
                     + ("AND i.source_id = :s " if source_id else ""))
            rows = (await session.execute(text(
                "SELECT i.title, i.content, i.confidence FROM collection_item i "
                f"WHERE {where} ORDER BY i.id DESC LIMIT 8"),
                {"t": t, **({"s": source_id} if source_id else {})})).mappings().all()
            groups: dict[str, list] = {}
            for r in rows:
                comp = (r["title"] or "未分组").split("：")[0][:12]  # 竞对名 = 标题前缀（采集源分组 v1）
                groups.setdefault(comp, []).append({"title": r["title"], "content": (r["content"] or "")[:300]})
            facts.update({"kind": "competitor_profile", "groups": groups,
                          "source_id": source_id, "items_new": payload.get("items_new")})
            facts["evidence"]["item_count"] = len(rows)
            _done()
        elif rule_id in ("ops.config_audit", "ops.onboard_guide"):  # D-02 A9 运营（快照/完成度——系统导出）
            t = tenant_id
            if rule_id == "ops.config_audit":
                flags_rows = (await session.execute(text(
                    "SELECT flag_key AS flag, enabled FROM sys_feature_flag WHERE tenant_id = :t"),
                    {"t": t})).mappings().all()
                undo_row = (await session.execute(text(
                    "SELECT count(*) AS changes FROM sys_audit_log WHERE tenant_id = :t "
                    "AND action LIKE 'config%' AND gmt_create_time >= now() - interval '30 days'"),
                    {"t": t})).scalar()
                facts.update({"kind": "config_audit",
                              "snapshot": {"flags": {r["flag"]: bool(r["enabled"]) for r in flags_rows},
                                           "approval_flows": int((await session.execute(text(
                                               "SELECT count(*) FROM approval_flow WHERE tenant_id = :t AND deleted_at IS NULL"),
                                               {"t": t})).scalar() or 0),
                                           "config_changes_30d": int(undo_row or 0),
                                           "undo_hours": 72}})
                facts["evidence"]["flag_count"] = len(flags_rows)
            else:
                uid = int(payload.get("user_id") or 0)
                done_rows = (await session.execute(text(
                    "SELECT DISTINCT action FROM sys_audit_log WHERE tenant_id = :t AND actor_id = :u "
                    "AND category IN ('CRM','KB','AI') LIMIT 20"), {"t": t, "u": uid})).mappings().all()
                done_actions = {r["action"] for r in done_rows}
                core = [("导入线索", "crm_lead", "lead.created"), ("创建客户", "crm_customer", "customer.created"),
                        ("提交审批", "审批", "approval.submitted"), ("使用问数", "问数", "nl2sql.query")]
                done, not_done = [], []
                for label, _kw, act in core:
                    (done if any(act in a for a in done_actions) else not_done).append(label)
                facts.update({"kind": "onboard_guide", "role": payload.get("role") or "sales",
                              "done": done, "not_done": not_done,
                              "days_since_join": int(payload.get("days_since_join") or 0)})
                facts["evidence"]["done_count"] = len(done)
            _done()
        elif rule_id == "report.monthly_perf":  # D-03 #18：月度绩效（rate 由 perf 模块算——模型不重算）
            # 真实表结构：perf_assessment 只有 self_total/manager_total（无 target_id/actual_value）；
            # 目标与达成从 perf_target + perf.service.actual_value 取（此前查不存在的列，事实包恒空）。
            from modules.perf.service import DIMENSIONS, actual_value

            t = tenant_id

            month = str(payload.get("period") or "").strip()
            if not month:
                if payload.get("month") == "last":
                    month = (datetime.now(UTC).date().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
                else:
                    month = datetime.now(UTC).strftime("%Y-%m")
            target_rows = (await session.execute(text(
                "SELECT pt.owner_id, u.realname AS name, pt.dimension, SUM(pt.amount) AS target "
                "FROM perf_target pt JOIN sys_user u ON u.id = pt.owner_id "
                "WHERE pt.tenant_id = :t AND pt.period = :p AND pt.owner_type = 5 "
                "AND pt.status = 2 AND pt.deleted_at IS NULL "
                "GROUP BY pt.owner_id, u.realname, pt.dimension ORDER BY u.realname, pt.dimension"),
                {"t": t, "p": month})).mappings().all()
            members: dict[int, dict] = {}
            for r in target_rows:
                uid = int(r["owner_id"])
                m = members.setdefault(uid, {"user_id": str(uid), "name": r["name"], "dimensions": []})
                target = float(r["target"] or 0)
                actual = float(await actual_value(session, tenant_id, month, int(r["dimension"]), 5, uid))
                rate = round(actual / target, 2) if target else None
                m["dimensions"].append({"dimension": int(r["dimension"]),
                                        "label": DIMENSIONS.get(int(r["dimension"]), str(r["dimension"])),
                                        "target": target, "actual": actual, "rate": rate})
                # 主口径：合同额（dimension=1）；无合同额目标时取首个维度
                if int(r["dimension"]) == 1 or "target" not in m:
                    m["target"], m["actual"], m["rate"] = target, actual, rate
            assess_rows = (await session.execute(text(
                "SELECT pa.user_id, u.realname AS name, pa.self_total, pa.manager_total, pa.status "
                "FROM perf_assessment pa JOIN sys_user u ON u.id = pa.user_id "
                "WHERE pa.tenant_id = :t AND pa.period = :p AND pa.deleted_at IS NULL "
                "ORDER BY u.realname LIMIT 50"), {"t": t, "p": month})).mappings().all()
            for a in assess_rows:
                uid = int(a["user_id"])
                m = members.setdefault(uid, {"user_id": str(uid), "name": a["name"],
                                             "target": None, "actual": None, "rate": None,
                                             "dimensions": []})
                m.update({"self_total": float(a["self_total"]) if a["self_total"] is not None else None,
                          "manager_total": float(a["manager_total"]) if a["manager_total"] is not None else None,
                          "assessment_status": int(a["status"] or 0)})
            facts.update({"kind": "monthly_perf", "period": month,
                          "members": list(members.values())})
            facts["evidence"]["member_count"] = len(members)
            _done()
    except Exception as exc:
        await log.awarning("fact pack failed", rule=rule_id, obj_type=obj_type, error=str(exc))
    return facts


def _clip_json(v, depth: int = 0):
    """模型输出的结构化字段裁剪（保留 bool/number/list 类型，只限制长度与层级）。"""
    if isinstance(v, str):
        return v[:200]
    if isinstance(v, (bool, int, float)) or v is None:
        return v
    if depth >= 3:
        return str(v)[:200]
    if isinstance(v, list):
        return [_clip_json(x, depth + 1) for x in v[:10]]
    if isinstance(v, dict):
        return {str(k)[:40]: _clip_json(vv, depth + 1) for k, vv in list(v.items())[:10]}
    return str(v)[:200]


def _code_confidence(value: dict, facts: dict) -> float:
    """〔R30〕代码计算置信度（模型不自报）：字段齐全度 + 数字接地 + 分数合法性。

    与 AI_DESIGN §3.1 的口径一致：LLM 自报置信度与真实准确率没有可靠相关性，却被用作
    升级/复核阈值——因此由确定性代码按「输出是否完整、结论里的数字是否都能在事实包找到」
    回填 0–0.95。低于阈值由使用方（卡片/治理台）决定是否人工复核，不在这里改写结论。
    """
    public_facts = {k: v for k, v in facts.items() if not str(k).startswith("_")}
    facts_text = json.dumps(public_facts, ensure_ascii=False, default=str)
    required = ("conclusion", "reason", "next_step")
    present = sum(1 for k in required if str(value.get(k) or "").strip())
    score = 0.35 + 0.15 * (present / len(required))  # 0.35–0.50：结构齐全度
    claim_text = f"{value.get('conclusion') or ''} {value.get('reason') or ''} {value.get('next_step') or ''}"
    numbers = [n.rstrip("%") for n in re.findall(r"\d+(?:\.\d+)?%?", claim_text)]
    if numbers:
        grounded = sum(1 for n in numbers if n in facts_text)
        score += 0.25 * (grounded / len(numbers))  # 数字接地率（编造数字直接压低）
    elif present == len(required):
        score += 0.10  # 无数字断言且结构完整：给基础分；空输出不享受此加分
    # V3-P0-2：调查证据加分（只按来源条数，不按模型自报；第二轮的 facts 带 investigation_*）
    inv_sources = (len(facts.get("investigation_memories") or [])
                   + len(facts.get("investigation_kb") or []))
    if inv_sources:
        score += min(0.12, 0.04 * inv_sources)
    try:
        raw_score = float(value.get("score"))
        if 0 <= raw_score <= 100:
            score += 0.05
    except (TypeError, ValueError):
        pass
    return round(min(score, 0.95), 3)


async def _infer(tenant_id: int, agent_id: str, skill_id: str, facts: dict,
                 *, skill_spec=None) -> tuple[dict, float | None, bool, dict]:
    """推理：模型可用 → skill rubric 推理（结构化结论+证据）；不可用 → 规则占位卡（显式降级）。

    SKILL.md body 即 system 提示（B-R08 生产线产物）；输出 JSON {conclusion, reason, next_step, score?}。
    走 '*.evaluate' 路由（快档结构化）；LLM 不可用/预算拒 → 规则占位卡 degraded=true（ADR-033 不静默）。
    置信度由 `_code_confidence` 计算，**不采信模型自报值**（〔R30〕）。
    """
    from infra.llm_gateway import LlmUnavailable, LocalPoolFull
    from infra.quota import QuotaExceeded

    fallback = ({"conclusion": "规则占位：模型暂不可用，建议人工复核",
                 "reason": "LLM unavailable", "next_step": "人工查看对象详情"},
                None, True, {"degraded_reason": "LLM unavailable"})
    version = "unknown"
    call_dc: int | None = None
    if skill_spec is not None:
        system = skill_spec.body or f"你是 {agent_id} 的评估助手。"
        version = skill_spec.version
        call_dc = skill_spec.max_data_class
    else:
        system = f"你是 {agent_id} 的评估助手。"

    # 〔R30〕置信度由代码计算后回填，模型不自报——提示词不再要求 confidence
    system += ('\n输出 JSON：{"conclusion": "...", "reason": "...", "next_step": "...", '
               '"score": 0-100 或 null}。只输出 JSON。')

    # 内部标记（_complete 等）不进 prompt：模型只应看到业务事实
    public_facts = {k: v for k, v in facts.items() if not str(k).startswith("_")}
    user = ("事实包（确定性查询，已按权限过滤）：\n"
            + json.dumps(public_facts, ensure_ascii=False, default=str))
    # 路由档位对齐 AI_DESIGN §8.1：报表/情报/投标/预警解读走 doc.long（长输出高质量），
    # 线索/商机/预审等快决策走 *.evaluate；运行期仍然只引用路由键（不直连端点）。
    route_key = ("doc.long" if skill_id.split(".", 1)[0] in {"report", "intel", "bid", "insight"}
                 else "*.evaluate")
    try:
        result = await call_model(
            tenant_id=tenant_id, route_key=route_key, system=system, user_content=user,
            temperature=0.2, max_tokens=700, agent_id=agent_id, skill_version=version,
            call_data_class=call_dc,
            state_truncated=False, pool_wait_s=30,
            kind="scheduled")  # OPS §3.3：巡检推理归 platform_scheduled 成本池，不计租户配额
    except (LlmUnavailable, LocalPoolFull, QuotaExceeded) as exc:
        await log.awarning("trigger infer degraded", skill=skill_id, error=str(exc))
        return fallback
    from ai.capture import _parse_json

    try:
        data = _parse_json(result.content)
    except Exception:
        return fallback
    value = {"conclusion": str(data.get("conclusion") or "")[:300],
             "reason": str(data.get("reason") or "")[:300],
             "next_step": str(data.get("next_step") or "")[:200],
             "score": data.get("score")}
    # Skill 的结构化扩展字段（审批缺项/风险因子/阶段建议等）此前被 _infer 丢弃，
    # 卡片与派生层只剩三句话——按白名单保留并逐项截断，避免模型输出任意膨胀。
    for k in ("missing", "risks", "risk", "stage_suggest", "items", "highlights",
              "gaps", "clauses", "findings", "recommendations", "next_actions",
              "duplicate", "duplicate_of"):
        if k not in data:
            continue
        value[k] = _clip_json(data[k])
    # 〔R30〕模型不返回/不采信 confidence：代码按结构完整度 + 数字接地计算
    return value, _code_confidence(value, facts), False, {
        "model": result.model, "endpoint_id": result.endpoint_id,
        "tokens_in": result.tokens_in, "tokens_out": result.tokens_out,
        "latency_ms": result.latency_ms, "first_token_ms": result.first_token_ms,
        "trace_id": result.trace_id,
    }


async def _investigate(session, *, tenant_id: int, agent_id: str, skill_id: str, facts: dict,
                       skill_spec, first_value: dict, first_confidence: float | None,
                       first_meta: dict) -> tuple[dict, float | None, bool, dict, list[dict], dict]:
    """V3-P0-2 调查式评估：低置信时只读调查记忆/知识，再评估一次。

    有界：最多 2 个工具、每个 ≤1 次、失败即停；第二轮置信度未提升 ≥0.03 则保留首轮。
    """
    steps: list[dict] = []
    memories: list[dict] = []
    kb_hits: list[dict] = []
    owner = int(facts.get("owner_user_id") or 0)
    anchor = {"crm_customer": "customer", "crm_opportunity": "project",
              "crm_lead": "project", "bid_request": "project"}.get(str(facts.get("obj_type") or ""))

    if owner and anchor and facts.get("obj_id"):
        try:
            from modules.identity.service import PrincipalContext
            from modules.memory.service import search as _mem_search

            p = PrincipalContext(user_id=owner, sid="trigger", tenant_id=tenant_id, membership_id=0)
            rows = await _mem_search(session, p=p, anchors=[{"type": anchor, "id": str(facts["obj_id"])}],
                                     query="风险 承诺 历史沟通 注意事项", k=3, include_user=False)
            memories = [{"content": str(m.get("value_text") or "")[:200],
                         "memory_id": str(m.get("id") or "")} for m in rows[:3]]
            steps.append({"tool": "memory.search", "ok": True, "n": len(memories),
                          "ms": None, "error": None})
        except Exception as exc:
            await log.awarning("investigation memory degraded", skill=skill_id, error=str(exc))
            steps.append({"tool": "memory.search", "ok": False, "n": 0, "ms": None,
                          "error": str(exc)[:120]})

    space = {"bid.parse_checklist": "bid_lib", "approval.pre_review": "precedent",
             "customer.profile": "corp_manual", "lead.evaluate": "corp_manual",
             "opp.evaluate": "corp_manual"}.get(skill_id)
    query = (f"{facts.get('title') or ''} {first_value.get('conclusion') or ''} "
             f"{first_value.get('reason') or ''}").strip()[:200]
    if query and space:
        try:
            from modules.kb.service import search as _kb_search

            res = await _kb_search(session, tenant_id, owner, query, space_key=space, k=4)
            kb_hits = [{"title": h.get("title"), "quote": (h.get("quote") or "")[:200],
                        "doc_id": h.get("doc_id"), "seq": h.get("seq")}
                       for h in (res.get("hits") or [])[:3]]
            steps.append({"tool": "kb.search", "ok": True, "n": len(kb_hits),
                          "ms": None, "error": None})
        except Exception as exc:
            await log.awarning("investigation kb degraded", skill=skill_id, error=str(exc))
            steps.append({"tool": "kb.search", "ok": False, "n": 0, "ms": None,
                          "error": str(exc)[:120]})

    sources = ([{"kind": "memory", "id": m["memory_id"]} for m in memories]
               + [{"kind": "kb", "doc_id": h.get("doc_id"), "seq": h.get("seq")} for h in kb_hits])
    if not sources:
        return first_value, first_confidence, False, first_meta, steps, {
            "rounds": 2, "tools": steps, "sources": [], "used": "first",
            "confidence_before": first_confidence, "confidence_after": first_confidence,
            "degraded": True, "reason": "no_evidence",
        }

    aug = dict(facts)
    aug["investigation_memories"] = memories
    aug["investigation_kb"] = kb_hits
    value2, conf2, degraded2, meta2 = await _infer(
        tenant_id, agent_id, skill_id, aug, skill_spec=skill_spec)

    merged_meta = dict(first_meta or {})
    for k in ("tokens_in", "tokens_out", "latency_ms"):
        merged_meta[k] = int(merged_meta.get(k) or 0) + int((meta2 or {}).get(k) or 0)
    merged_meta["model"] = (meta2 or {}).get("model") or merged_meta.get("model")
    merged_meta["trace_id"] = (meta2 or {}).get("trace_id") or merged_meta.get("trace_id")

    improved = (not degraded2 and conf2 is not None and first_confidence is not None
                and float(conf2) >= float(first_confidence) + 0.03)
    chosen = dict(value2 if improved else first_value)
    info = {
        "rounds": 2, "tools": steps, "sources": sources,
        "used": "second" if improved else "first",
        "confidence_before": first_confidence,
        "confidence_after": float(conf2) if conf2 is not None else first_confidence,
        "degraded": bool(degraded2),
        "reason": None if improved else ("second_pass_degraded" if degraded2 else "no_improvement"),
    }
    chosen["investigation"] = info
    return chosen, (conf2 if improved else first_confidence), False, merged_meta, steps, info


async def run_trigger_task_safe(tenant_id: int, card: dict) -> dict:
    """worker 任务入口（异常不逃逸——触发任务失败不重试毒丸，记 degraded 卡即可）。"""
    try:
        return await run_trigger_task(tenant_id, card)
    except Exception as exc:
        await log.aerror("trigger task failed", rule=card.get("rule_id"), error=str(exc))
        return {"ok": False, "reason": str(exc)[:200]}


async def _contract_screen_task(session, tenant_id: int, facts: dict, file_id: int) -> tuple[dict, float | None, bool]:
    """D-03 条款初筛触发执行（组装层）：附件文件 → docparse 解析 → screen_contract_clauses。

    解析/初筛失败 → 规则占位卡（degraded 显式——与 _infer 的降级口径一致）。"""
    import asyncio as _aio

    try:
        from modules.collection.intel import screen_contract_clauses
        from modules.docparse import parse_layout
        from infra import storage

        from sqlalchemy import text as _t

        sf = (await session.execute(_t(
            "SELECT id, file_name, storage_key, storage_path FROM sys_file WHERE id = :f AND tenant_id = :t"),
            {"f": file_id, "t": tenant_id})).mappings().first()
        if sf is None:
            facts["note"] = "附件文件不存在"
            return {"conclusion": "合同附件不可读——请人工检查", "clauses": []}, None, True
        raw = await _aio.to_thread(storage.get_object_raw, sf["storage_key"] or f"local:{sf['storage_path']}")
        if not raw:
            facts["note"] = "附件内容为空"
            return {"conclusion": "合同附件不可读——请人工检查", "clauses": []}, None, True
        ext = (sf["file_name"] or "").rsplit(".", 1)[-1].lower() or "pdf"
        doc = await _aio.to_thread(parse_layout, raw, ext, tenant_id)
        text = doc.to_markdown()[:30000]
        from ai.skill_registry import try_resolve_skill

        spec = await try_resolve_skill(session, tenant_id, "contract.clause_screen",
                                       agent_id="a4_intel")
        out = await screen_contract_clauses(
            session, tenant_id, text,
            skill_body=spec.body if spec else None,
            skill_version=spec.version if spec else "v1",
            skill_data_class=spec.max_data_class if spec else None)
        highs = [c for c in out.get("clauses", []) if c.get("risk") == "high"]
        return {"conclusion": f"条款初筛完成：{out.get('total_clauses', 0)} 条中 {len(highs)} 条高风险"
                              f"（summary: {out.get('summary', '')[:120]}）",
                "high_clauses": highs[:5], "rag_used": out.get("rag_used")}, 0.85, False
    except Exception as exc:
        await log.awarning("contract screen degraded", error=str(exc))
        return {"conclusion": "条款初筛暂不可用（解析/模型异常）——请人工审查附件", "clauses": []}, None, True
