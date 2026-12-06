"""触发任务执行体（B-R02；worker 组装层——同时 import ai 与 modules 的唯一合法位置之一）。

链路：引擎 TaskCard → 事实包（确定性查询，带权限过滤）→ skill 推理（有 SKILL.md 且模型可用）
→ 产出 = **派生层（ai_derived）+ Inbox 卡片**（建议卡，永不直接写业务字段）。

inferred 硬闸（§6.14-4）：strength=inferred 的任务**禁止任何业务写入**——执行体只调 READ 面
（事实包）与派生层写入；G1-2 用例断言 inferred 任务的业务写 = 0。
"""
from __future__ import annotations

import hashlib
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

    # B-G03：每次触发一个 run span 导出 OTLP→Langfuse（问题清单 B-P0-4——「每次触发 start span，
    # 链到触发事件源」）；run_span 会把当前 span 放进 ContextVar，网关发起的 LLM 调用自动继承
    # 同一 trace 并挂为子 span（不再出现「触发 trace 与 LLM trace 各一条」）
    from infra.otel import mark_span_error, run_span

    async with run_span("trigger.task", {
        "novacrm.rule_id": rule_id, "novacrm.agent_id": agent_id, "novacrm.skill_id": skill_id,
        "novacrm.strength": strength, "novacrm.tenant_id": int(tenant_id),
        "novacrm.event": str(card.get("event") or payload.get("event") or ""),
    }) as span:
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
        # B-W06 记忆消费面扩面（2026-11-28 核查补缺，第 3 处）：评估类 skill 推理前按
        # owner 投影检索对象锚定记忆——软知识单独段落进事实包（memories 键），仅供脉络参考；
        # 锚点预鉴权由 memory.service 承担（〔MM2〕/〔MM10〕记忆不参与授权）。失败降级不阻断。
        if skill_id != "contract.clause_screen" and facts.get("owner_user_id"):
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
        if skill_id == "contract.clause_screen":
            value, confidence, degraded = await _contract_screen_task(
                session, tenant_id, facts, int(payload.get("file_id") or 0))
        else:
            value, confidence, degraded = await _infer(tenant_id, agent_id, skill_id, facts,
                                                       skill_spec=skill_spec)
        obj_type, obj_id = facts.get("obj_type", "unknown"), facts.get("obj_id", 0)
        span.set_attribute("novacrm.degraded", bool(degraded))
        span.set_attribute("novacrm.obj_type", str(obj_type))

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
             "c": confidence, "sid": skill_id, "sv": skill_version, "aid": agent_id, "rid": None, "m": None})

        # Inbox 卡片（建议卡；同一对象同时最多一张待决卡片——PRD §5.1）
        title = f"AI 评估：{facts.get('title') or obj_type}"
        body = json.dumps({"conclusion": value.get("conclusion"), "next_step": value.get("next_step"),
                           "strength": strength, "degraded": degraded,
                           "skill": skill_id}, ensure_ascii=False)[:500]
        await notify(session, tenant_id=tenant_id, user_id=int(facts.get("owner_user_id") or 0),
                     category="ai_card", title=title, content=body,
                     ref={"obj_type": obj_type, "obj_id": str(obj_id)})
        await session.commit()
    return {"ok": True, "rule": rule_id, "degraded": degraded, "observed": observe}


async def _fact_pack(session, rule_id: str, payload: dict, tenant_id: int = 0) -> dict:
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
        elif rule_id == "intel.daily_scan":  # D-02 A4 信号扫描（池内条目→竞对画像素材——增量游标）
            t = tenant_id
            rows = (await session.execute(text(
                "SELECT i.title, i.content, i.confidence FROM collection_item i "
                "WHERE i.tenant_id = :t AND i.pool_status = 'pooled' AND i.deleted_at IS NULL "
                "ORDER BY i.id DESC LIMIT 8"), {"t": t})).mappings().all()
            groups: dict[str, list] = {}
            for r in rows:
                comp = (r["title"] or "未分组").split("：")[0][:12]  # 竞对名 = 标题前缀（采集源分组 v1）
                groups.setdefault(comp, []).append({"title": r["title"], "content": (r["content"] or "")[:300]})
            facts.update({"kind": "competitor_profile", "groups": groups})
            facts["evidence"]["item_count"] = len(rows)
        elif rule_id in ("ops.config_audit", "ops.onboard_guide"):  # D-02 A9 运营（快照/完成度——系统导出）
            t = tenant_id
            if rule_id == "ops.config_audit":
                flags_rows = (await session.execute(text(
                    "SELECT flag, enabled FROM sys_feature_flag WHERE tenant_id = :t AND deleted_at IS NULL"),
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
        elif rule_id == "report.monthly_perf":  # D-03 #18：月度绩效（rate 由 perf 模块算——模型不重算）
            t = tenant_id
            perf_rows = (await session.execute(text(
                "SELECT u.realname AS name, pt.target_value AS target, pa.actual_value AS actual "
                "FROM perf_assessment pa JOIN perf_target pt ON pt.id = pa.target_id "
                "JOIN sys_user u ON u.id = pa.user_id "
                "WHERE pa.tenant_id = :t AND pa.deleted_at IS NULL LIMIT 10"),
                {"t": t})).mappings().all()
            members = []
            for r in perf_rows:
                target = float(r["target"] or 0)
                actual = float(r["actual"] or 0)
                rate = round(actual / target, 2) if target else None  # rate 由代码算（〔R3〕）
                members.append({"name": r["name"], "target": target, "actual": actual, "rate": rate})
            facts.update({"kind": "monthly_perf", "members": members})
            facts["evidence"]["member_count"] = len(members)
    except Exception as exc:
        await log.awarning("fact pack partial", rule=rule_id, error=str(exc))
    return facts


async def _infer(tenant_id: int, agent_id: str, skill_id: str, facts: dict,
                 *, skill_spec=None) -> tuple[dict, float | None, bool]:
    """推理：模型可用 → skill rubric 推理（结构化结论+证据+置信）；不可用 → 规则占位卡（显式降级）。

    SKILL.md body 即 system 提示（B-R08 生产线产物）；输出 JSON {conclusion, reason, next_step, score?}。
    走 '*.evaluate' 路由（快档结构化）；LLM 不可用/预算拒 → 规则占位卡 degraded=true（ADR-033 不静默）。
    """
    from infra.llm_gateway import LlmUnavailable, LocalPoolFull, chat_completion
    from infra.quota import QuotaExceeded

    fallback = ({"conclusion": "规则占位：模型暂不可用，建议人工复核",
                 "reason": "LLM unavailable", "next_step": "人工查看对象详情"},
                None, True)
    version = "unknown"
    call_dc: int | None = None
    if skill_spec is not None:
        system = skill_spec.body or f"你是 {agent_id} 的评估助手。"
        version = skill_spec.version
        call_dc = skill_spec.max_data_class
    else:
        system = f"你是 {agent_id} 的评估助手。"

    system += ('\n输出 JSON：{"conclusion": "...", "reason": "...", "next_step": "...", '
               '"score": 0-100 或 null, "confidence": 0-1}。只输出 JSON。')

    user = ("事实包（确定性查询，已按权限过滤）：\n" + json.dumps(facts, ensure_ascii=False, default=str))
    try:
        result = await chat_completion(
            tenant_id=tenant_id, route_key="*.evaluate", system=system, user_content=user,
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
