"""工作记忆（P1-1；AI_DESIGN §6.3 / MEMORY §11）：Valkey 会话窗口 + token 预算裁剪。

口径：
- 键 `sess:{tenant_id}:{membership_id}:{session_id}`：tenant 与 membership 同时入键，连接池复用/
  代码错误都不会串会话；user scope 以 membership 为键（MM3，统一身份下跨子公司隔离）。
- 闲置 24h 过期；每次写入刷新 TTL。
- 预算制而非轮数制：按估算 token 从新到旧保留，超出预算的旧轮次压成确定性摘要（不调用 LLM，
  避免在首字前再叠一次模型延迟；摘要只保留用户诉求/纠正/待办等可复用要点）。
- 压缩产物只留在工作记忆，不直接进语义记忆（语义记忆只经 memory.extract 抽取链路，MEMORY §11）。
"""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime

from infra.cache import get_valkey
from infra.log import get_logger

log = get_logger("working_memory")

IDLE_TTL_S = 24 * 3600
MAX_MESSAGES = 40
KEEP_RECENT = 12
SUMMARY_MAX_CHARS = 2000
_SID = re.compile(r"[^A-Za-z0-9_-]")


def session_key(tenant_id: int, membership_id: int, session_id: str) -> str:
    sid = _SID.sub("", (session_id or "default"))[:64] or "default"
    return f"sess:{int(tenant_id)}:{int(membership_id)}:{sid}"


def estimate_tokens(text: str) -> int:
    """中文为主的口径（与 llm_gateway 的装配预算同源：字符数 × 0.6）。"""
    return max(1, int(len(text or "") * 0.6))


def _compact(record: dict) -> dict:
    """消息裁剪（成本最低的一层）：旧消息压缩为确定性摘要，只保留最近 KEEP_RECENT 条。"""
    messages = list(record.get("messages") or [])
    if len(messages) <= MAX_MESSAGES:
        return record
    older, recent = messages[:-KEEP_RECENT], messages[-KEEP_RECENT:]
    lines = []
    for m in older:
        content = str(m.get("content") or "").strip().replace("\n", " ")
        if not content:
            continue
        prefix = "用户" if m.get("role") == "user" else "助手"
        lines.append(f"- {prefix}：{content[:160]}")
    summary = "\n".join(lines)
    merged = (str(record.get("summary") or "") + "\n" + summary).strip()
    record["summary"] = merged[-SUMMARY_MAX_CHARS:]
    record["messages"] = recent
    return record


def render_context(record: dict, budget_tokens: int) -> str:
    """把工作记忆渲染成一段用户消息前缀；按 token 预算从新到旧保留，超出的轮次明确标注省略。"""
    summary = str(record.get("summary") or "").strip()
    messages = list(record.get("messages") or [])
    parts: list[str] = []
    used = estimate_tokens(summary)
    kept = 0
    for m in reversed(messages):
        content = str(m.get("content") or "").strip()
        if not content:
            continue
        prefix = "用户" if m.get("role") == "user" else "助手"
        line = f"{prefix}：{content[:1200]}"
        cost = estimate_tokens(line)
        if used + cost > budget_tokens and kept:
            continue
        parts.append(line)
        used += cost
        kept += 1
    parts.reverse()
    blocks = []
    if summary:  # 摘要也受预算约束：按估算 token 折算字符数，只留尾部
        blocks.append("更早对话摘要：\n" + summary[-max(200, int(budget_tokens / 0.6)):])
    total = len([m for m in messages if str(m.get("content") or "").strip()])
    if kept < total:
        blocks.append(f"（更早的对话已省略，仅保留最近 {kept} 条）")
    if parts:
        blocks.append("最近对话：\n" + "\n".join(parts))
    return "\n\n".join(blocks)


async def load_session(tenant_id: int, membership_id: int, session_id: str) -> dict:
    try:
        raw = await get_valkey().get(session_key(tenant_id, membership_id, session_id))
        if raw:
            data = json.loads(raw)
            if isinstance(data, dict):
                return {"summary": str(data.get("summary") or ""),
                        "messages": [m for m in (data.get("messages") or []) if isinstance(m, dict)],
                        "updated_at": data.get("updated_at")}
    except Exception as exc:  # noqa: BLE001
        await log.awarning("working memory load degraded", error=str(exc))
    return {"summary": "", "messages": [], "updated_at": None}


async def append_turn(tenant_id: int, membership_id: int, session_id: str, *,
                      user_text: str, assistant_text: str) -> None:
    """追加一轮对话并做预算压缩；失败只告警（工作记忆是增强，不是业务前提）。"""
    try:
        record = await load_session(tenant_id, membership_id, session_id)
        now = datetime.now(UTC).isoformat()
        msgs = list(record.get("messages") or [])
        msgs.append({"role": "user", "content": (user_text or "")[:4000], "ts": now})
        msgs.append({"role": "assistant", "content": (assistant_text or "")[:8000], "ts": now})
        record["messages"] = msgs
        record["updated_at"] = now
        record = _compact(record)
        await get_valkey().set(session_key(tenant_id, membership_id, session_id),
                               json.dumps(record, ensure_ascii=False), ex=IDLE_TTL_S)
    except Exception as exc:  # noqa: BLE001
        await log.awarning("working memory save degraded", error=str(exc))


async def save_session(tenant_id: int, membership_id: int, session_id: str, record: dict) -> None:
    """直写缓存（HM1 on 态：事件表权威，Valkey 仅缓存——派生结果回填；失败只告警）。"""
    try:
        await get_valkey().set(session_key(tenant_id, membership_id, session_id),
                               json.dumps(record, ensure_ascii=False), ex=IDLE_TTL_S)
    except Exception as exc:  # noqa: BLE001
        await log.awarning("working memory cache backfill degraded", error=str(exc))


__all__ = ["IDLE_TTL_S", "append_turn", "estimate_tokens", "load_session", "render_context",
           "save_session", "session_key"]
