"""场景话术/邮件起草（C-R08；设计 v2.2 §5.2 / §5.8——Skill + 记忆偏好 + 引用；发送一律人工〔R50〕）。

场景：payment_remind（回款催收——账龄分级由代码算〔R3〕算术归规则）、followup（跟进话术）、
mail（通用邮件）。记忆偏好经 modules.memory.service.search（模块内互调——预鉴权在服务层，
fail-closed）取客户偏好注入语气适配；事实包确定性查询；草稿落派生层由组装层完成。
LLM 不可用 → 降级返回模板话术并显式标记 degraded（不静默）。
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.llm_gateway import chat_completion
from infra.llm_json import parse_json_object

ROUTE_KEY = "*.evaluate"
AGENT_ID = "a3_project"
SKILL_ID = "mail.draft"
SCENES = ("payment_remind", "followup", "mail")
AGING_STAGES = ((90, "严重逾期——正式函件口径，明确后果与对账要求"),
                (60, "明显逾期——郑重催办口径，给出对账与付款安排建议"),
                (30, "一般逾期——友好提醒口径，确认付款流程状态"),
                (0, "临期提醒——服务口径，确认回款计划无变化"))


def aging_stage(days: int) -> str:
    """账龄分级（确定性〔R3〕——话术口径由代码定，模型只润色表达）。"""
    for threshold, label in AGING_STAGES:
        if days >= threshold:
            return label
    return AGING_STAGES[-1][1]


async def receivable_factpack(session: AsyncSession, tenant_id: int, receivable_id: int) -> dict:
    """催收事实包（确定性）：回款记录 + 合同名 + 逾期天数（账龄算术归代码）。"""
    row = (await session.execute(text(
        "SELECT r.id, r.money, r.return_time, r.check_status, c.name AS contract_name, c.customer_id "
        "FROM crm_receivable r LEFT JOIN crm_contract c ON c.id = r.contract_id AND c.tenant_id = r.tenant_id "
        "WHERE r.tenant_id = :t AND r.id = :rid AND r.deleted_at IS NULL"),
        {"t": tenant_id, "rid": receivable_id})).mappings().first()
    if row is None:
        return {}
    days = 0
    if row["return_time"]:
        days = max(0, (datetime.now(UTC) - row["return_time"]).days)
    return {"receivable_id": row["id"], "amount": float(row["money"] or 0),
            "due_time": str(row["return_time"])[:10] if row["return_time"] else None,
            "overdue_days": days, "aging_stage": aging_stage(days),
            "check_status": row["check_status"], "contract_name": row["contract_name"]}


async def memory_preferences(session: AsyncSession, p, customer_id: int | None) -> list[dict]:
    """客户偏好 + 本人风格记忆（〔MM2〕多锚点预鉴权在 memory service 内 fail-closed；失败降级空列表）。

    无 customer_id 时仍取本人 user scope 偏好（user.reply_style）——个人风格不依赖客户锚点。"""
    try:
        from modules.memory.service import search as mem_search

        # include_user=True：草稿仅落本人（ai_derived obj_id=user_id），本人回复风格偏好可参与语气适配
        anchors = [{"type": "customer", "id": str(customer_id)}] if customer_id else []
        hits = await mem_search(session, p=p, anchors=anchors,
                                query="沟通偏好 合作风格 注意事项 回复风格", k=3, include_user=True)
        return [{"scope": "user" if int(h.get("scope_type") or 0) == 4 else "customer",
                 "content": str(h.get("value_text") or "")[:200],
                 "memory_id": str(h.get("id") or "")} for h in (hits or [])[:3]]
    except Exception:
        return []


async def draft_message(session: AsyncSession, tenant_id: int, *, scene: str, factpack: dict,
                        memories: list[dict], tone: str = "专业", skill_body: str | None = None,
                        skill_version: str = "v1", skill_data_class: int | None = None) -> dict:
    """起草（LLM）：事实包 + 记忆偏好 + 语气 → 草稿（subject/body）；引用 = 事实包键与记忆 id。"""
    import json as _json

    if scene not in SCENES:
        raise ValueError(f"scene 须为 {SCENES} 之一")
    system = skill_body or ("你是 B2B 销售的消息起草助手。基于事实包与客户偏好记忆起草，严格输出 JSON："
                            '{"subject": "标题", "body": "正文（称呼/事由/诉求/行动请求/落款）"}。'
                            "遵守客户沟通偏好记忆；不得编造事实包外的数字与承诺；催收口径按账龄分级执行。")
    user = (f"场景：{scene}（{aging_stage(factpack.get('overdue_days', 0)) if scene == 'payment_remind' else '常规沟通'}）\n"
            f"语气：{tone}\n事实包（数字以此为准）：\n{_json.dumps(factpack, ensure_ascii=False, default=str)}\n"
            f"客户偏好记忆：\n{_json.dumps(memories, ensure_ascii=False)}\n\n起草消息。")
    result = await chat_completion(tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id=AGENT_ID,
                                   skill_version=skill_version, system=system, user_content=user,
                                   response_json=True, max_tokens=700, temperature=0.4,
                                   call_data_class=skill_data_class)
    parsed = parse_json_object(result.content) or {}
    return {"subject": str(parsed.get("subject") or "")[:200], "body": str(parsed.get("body") or "")[:2000],
            "references": {"factpack_keys": sorted(factpack.keys()),
                           "memory_ids": [m["memory_id"] for m in memories if m.get("memory_id")]},
            "model": result.model,
            "usage": {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out}}


def fallback_template(scene: str, factpack: dict) -> dict:
    """降级模板（LLM 不可用）：确定性文案 + degraded 显式（不静默；ADR-033 口径）。"""
    if scene == "payment_remind":
        subject = f"回款提醒：{factpack.get('contract_name') or '合同'}款项目前状态确认"
        body = (f"您好：\n合同「{factpack.get('contract_name') or ''}」项下应收款 "
                f"{factpack.get('amount') or ''} 元，账期已过 {factpack.get('overdue_days') or 0} 天。"
                "请协助确认付款流程状态，如有疑问欢迎联系对账。\n\n（系统模板——AI 起草暂不可用）")
    else:
        subject = "跟进沟通"
        body = "您好：\n想与您同步一下项目近况，并了解您这边的安排。方便时回复，谢谢。\n\n（系统模板——AI 起草暂不可用）"
    return {"subject": subject, "body": body, "references": {"factpack_keys": sorted(factpack.keys()),
                                                             "memory_ids": []},
            "model": None, "degraded": True}


__all__ = ["draft_message", "receivable_factpack", "memory_preferences", "aging_stage",
           "fallback_template", "SCENES", "SKILL_ID", "AGENT_ID"]
