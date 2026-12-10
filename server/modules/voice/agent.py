"""语音 Agent 意图与应答（V3-P2-1）。

输入已转写文本；输出意图/回答/任务草案/引用。写操作只产草案，由 api 层转 Plan（人确认）。
不直接调用 ASR——组装层负责音频→文本，便于单测与降级。
"""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from infra.llm_gateway import ContractError, LlmUnavailable, LocalPoolFull
from infra.log import get_logger
from infra.quota import QuotaExceeded
from modules.kb.service import search as kb_search
from infra.model_call import call_model

log = get_logger("voice.agent")

TASK_WORDS = ("提醒", "安排", "建任务", "待办", "跟进", "约一下", "约个", "下周", "明天", "后天")
QUERY_WORDS = ("查", "找", "多少", "谁", "哪", "情况", "汇总", "统计", "怎么样", "有没有")


def classify_intent(text: str) -> str:
    t = text or ""
    if any(w in t for w in TASK_WORDS):
        return "create_task"
    if any(w in t for w in QUERY_WORDS):
        return "query"
    return "chat"


def extract_task(text: str) -> dict:
    """从口述里抽任务标题与截止时间（确定性；抽不到则交给人在 Plan 里补）。"""
    stripped = re.sub(r"^(帮我|请|麻烦|给我|提醒我|记一下|安排)\s*", "", (text or "").strip()).strip()
    title = re.sub(r"(明天|后天|下周|今天).*$", "", stripped).strip("，。；; ")
    if not title:  # 例「提醒我明天给王总回电话」→ 只去掉时间词，保留动作
        title = re.sub(r"(明天|后天|下周|今天)", "", stripped).strip() or (text or "")[:60]
    now = datetime.now(UTC)
    deadline = None
    if "后天" in text:
        deadline = now + timedelta(days=2)
    elif "明天" in text:
        deadline = now + timedelta(days=1)
    elif "下周" in text:
        deadline = now + timedelta(days=7)
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", text or "")
    if m:
        try:
            deadline = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), 10, 0, tzinfo=UTC)
        except ValueError:
            pass
    return {"title": title[:200], "deadline": deadline.isoformat() if deadline else None}


async def run_agent(session: AsyncSession, *, tenant_id: int, user_id: int, transcript: str,
                    caller_tokens: list[str] | None = None) -> dict:
    text = (transcript or "").strip()
    if not text:
        return {"intent": "chat", "answer": "没有听清，请再说一遍。", "degraded": True}
    intent = classify_intent(text)
    if intent == "create_task":
        task = extract_task(text)
        return {"intent": intent, "answer": f"已生成任务提案：{task['title']}（确认后创建）。",
                "task": task, "degraded": False}
    if intent == "query":
        try:
            res = await kb_search(session, tenant_id, user_id, text, k=3,
                                  caller_tokens=caller_tokens)
            hits = res.get("hits") or []
            if hits:
                titles = "、".join(str(h.get("title") or "") for h in hits[:3])
                return {"intent": intent, "answer": f"找到 {len(hits)} 条相关资料：{titles}",
                        "citations": [{"title": h.get("title"), "quote": (h.get("quote") or "")[:120]}
                                      for h in hits[:3]], "degraded": False}
            return {"intent": intent, "answer": "知识库里没有找到直接相关的内容，建议换个说法。",
                    "citations": [], "degraded": False}
        except Exception as exc:
            log.warning("voice query degraded", error=str(exc))
            return {"intent": intent, "answer": "检索暂不可用，请稍后再试。", "degraded": True}
    try:
        result = await call_model(
            tenant_id=tenant_id, route_key="chat.assistant",
            system="你是 NovaCRM 语音助手。用 1-2 句简体中文回答；不做承诺、不编造数据。",
            user_content=text, temperature=0.2, max_tokens=300, agent_id="m0_copilot",
            skill_version="voice.agent@v1", call_data_class=2, state_truncated=False)
        return {"intent": intent, "answer": result.content.strip()[:500],
                "model": result.model, "degraded": False}
    except (LlmUnavailable, LocalPoolFull, QuotaExceeded, ContractError) as exc:
        log.warning("voice chat degraded", error=str(exc))
        return {"intent": intent, "answer": "AI 助手暂不可用，请稍后再试。", "degraded": True}
