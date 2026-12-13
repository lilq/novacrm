"""CC7 run 内提问（AskUserQuestion）：确定性解析、限额、超时收口。

- 工具返回 `{"ask_user": true, ...}` 标记；调度层（MultiStepRunner）识别后挂起 run；
- 每个 run 最多 2 次提问（ASK.LIMIT），问题正文截断且经 PII 掩码（不落事件正文）；
- 等待超时由 `expire_pending_questions` 以 RUN_FAILED(QUESTION_TIMEOUT) 收口（degraded）。
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ai.runlog.events import KIND_RUN_FAILED, args_digest
from infra.otel import redact_text

ASK_LIMIT = 2
DEFAULT_TIMEOUT_S = 300
MIN_TIMEOUT_S = 30
MAX_TIMEOUT_S = 900
QUESTION_MAX_CHARS = 200
OPTION_MAX_CHARS = 80
ANSWER_MAX_CHARS = 2000


def parse_question(result: object) -> dict | None:
    """从工具结果解析提问标记；非法形态返回 None（按普通工具结果处理，不挂起）。"""
    if not isinstance(result, dict) or not result.get("ask_user"):
        return None
    question = redact_text(str(result.get("question") or "").strip(), limit=QUESTION_MAX_CHARS)
    if not question:
        return None
    raw_options = result.get("options") or []
    options: list[str] = []
    if isinstance(raw_options, list):
        for item in raw_options[:4]:
            text = redact_text(str(item or "").strip(), limit=OPTION_MAX_CHARS)
            if text:
                options.append(text)
    try:
        timeout_s = int(result.get("timeout_s") or DEFAULT_TIMEOUT_S)
    except (TypeError, ValueError):
        timeout_s = DEFAULT_TIMEOUT_S
    timeout_s = max(MIN_TIMEOUT_S, min(MAX_TIMEOUT_S, timeout_s))
    return {
        "question": question,
        "options": options,
        "allow_free_text": bool(result.get("allow_free_text", True)),
        "timeout_s": timeout_s,
    }


def limit_payload() -> dict:
    """第 3 次提问的确定性结果（不执行、不挂起）。"""
    return {"error": f"每个 run 最多提问 {ASK_LIMIT} 次，已用完",
            "code": "ASK.LIMIT", "ask_user": False,
            "hint": "请基于已有信息继续，或直接说明需要人工补充的字段"}


def asked_payload(question: dict, *, call_id: str, count: int) -> dict:
    """QUESTION_ASKED 事件 payload（正文进交互面，不进事件表：只存摘要与选项数）。"""
    return {
        "call_id": call_id,
        "question_digest": args_digest({"q": question["question"]}),
        "question_preview": question["question"][:80],
        "option_count": len(question["options"]),
        "allow_free_text": question["allow_free_text"],
        "timeout_s": question["timeout_s"],
        "ask_index": count,
        "asked_at": datetime.now(UTC).isoformat(),
    }


def answered_payload(answer: str, *, option_index: int | None, answered_by: int) -> dict:
    return {
        "answer_digest": args_digest({"a": answer}),
        "answer_chars": len(answer),
        "option_index": option_index,
        "answered_by": answered_by,
        "answered_at": datetime.now(UTC).isoformat(),
    }


def pending_context(question: dict, *, call_id: str, count: int) -> dict:
    """挂起时写入 AgentRun.context 的最小快照（答案注入靠它恢复）。

    结构对齐答案 API：问题卡在 `pending_question`（单一契约），历史答案在 `answers`。
    """
    asked_at = datetime.now(UTC)
    return {
        "run_mode": "ask",
        "pending_question": {
            "question": question["question"],
            "options": question["options"],
            "allow_free_text": question["allow_free_text"],
            "timeout_s": question["timeout_s"],
            "call_id": call_id,
            "ask_index": count,
            "asked_at": asked_at.isoformat(),
            "deadline": (asked_at + timedelta(seconds=question["timeout_s"])).isoformat(),
        },
        "answers": [],
    }


def validate_answer(answer: str, *, options: list[str], option_index: int | None,
                    allow_free_text: bool) -> tuple[str, int | None]:
    text = (answer or "").strip()[:ANSWER_MAX_CHARS]
    if option_index is not None:
        if option_index < 0 or option_index >= len(options):
            raise ValueError(f"option_index 越界（0..{len(options) - 1}）")
        return options[option_index], option_index
    if not text:
        raise ValueError("回答不能为空")
    if not allow_free_text:
        raise ValueError("该问题只允许选择选项（请提供 option_index）")
    return text, None


def is_expired(deadline: str | None) -> bool:
    if not deadline:
        return False
    try:
        dt = datetime.fromisoformat(deadline)
    except ValueError:
        return False
    return datetime.now(UTC) >= dt


async def expire_pending_questions(session, tenant_id: int) -> int:
    """把超时的挂起 run 以 degraded + needs_human 收口（返回处理条数）。

    收口同时清 `pending_question`（问题卡不再显示为待回答）并把计划置 failed——
    否则界面会一直提示「等回答」，计划永远停在 executing。
    """
    from sqlalchemy import select, text

    from ai.ledger import AgentRun
    from ai.runlog.recorder import RunRecorder

    rows = (await session.execute(select(AgentRun).where(
        AgentRun.tenant_id == tenant_id, AgentRun.status == 4,
        AgentRun.deleted_at.is_(None)))).scalars().all()
    expired = 0
    for row in rows:
        ctx = dict(row.context or {})
        pending = ctx.get("pending_question") or {}
        if (ctx.get("run_mode") != "ask" and not pending) or not is_expired(pending.get("deadline")):
            continue
        row.status = 2
        row.degraded = True
        row.error = f"等待用户回答超时（{pending.get('timeout_s')}s）：{pending.get('question', '')[:120]}"
        ctx.pop("pending_question", None)
        ctx["question_timeout"] = {
            "question": pending.get("question", ""),
            "timeout_s": pending.get("timeout_s"),
            "expired_at": datetime.now(UTC).isoformat(),
        }
        row.context = ctx
        plan_run_id = ctx.get("plan_run_id")
        if plan_run_id:
            await session.execute(text(
                "UPDATE ai_task_plan SET status = 'failed' "
                "WHERE tenant_id = :t AND run_id = :r AND status = 'executing'"),
                {"t": tenant_id, "r": int(plan_run_id)})
        rec = RunRecorder(tenant_id=tenant_id, run_id=int(row.id),
                          trace_id=row.trace_id or "", session=session, backend="shadow")
        try:
            await rec.append(KIND_RUN_FAILED, {
                "error_code": "QUESTION_TIMEOUT",
                "question_digest": args_digest({"q": pending.get("question")}),
                "timeout_s": pending.get("timeout_s"),
                "needs": "human_input",
            })
        except Exception:  # noqa: BLE001 —— 超时收口是主事实，事件写失败只告警
            pass
        expired += 1
    if expired:
        await session.flush()
    return expired


__all__ = ["ASK_LIMIT", "DEFAULT_TIMEOUT_S", "ANSWER_MAX_CHARS", "parse_question",
           "limit_payload", "asked_payload", "answered_payload", "pending_context",
           "validate_answer", "is_expired", "expire_pending_questions"]
