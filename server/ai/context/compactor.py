"""CC3 上下文压缩：microcompact + 结构化摘要 + 压缩后重注入。

与 HM10 的关系：
- HM10 是「会话摘要事件」的 LLM 可选增强；本模块是运行期 messages 的确定性压缩，
  off 时行为与现状等价；
- 只压缩 user/assistant/system 文本，不删除 tool 消息（保持 tool_call_id 配对）；
- 摘要继承数字/引用保留口径，压缩后由调用方重注入当前计划/工具/未回答问题。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ai.working_memory import estimate_tokens

SUMMARY_MAX_CHARS = 2000
KEEP_RECENT_DEFAULT = 8
# 数字/引用清单上限（W2 出口：压缩后数字保留率 ≥0.95——清单放在摘要尾部，裁剪先丢叙述）
FACT_NUMBER_LIMIT = 200
FACT_CITATION_LIMIT = 60


def _facts(older: list[dict]) -> str:
    """从被压缩消息里抽取去重数字与引用标记（确定性；不引入模型）。"""
    nums: list[str] = []
    cites: list[str] = []
    for m in older:
        content = str(m.get("content") or "")
        nums.extend(re.findall(r"\d+(?:\.\d+)?", content))
        cites.extend(re.findall(r"\[[A-Za-z]+:[^\]\s]+\]", content))
    nums = list(dict.fromkeys(nums))[:FACT_NUMBER_LIMIT]
    cites = list(dict.fromkeys(cites))[:FACT_CITATION_LIMIT]
    parts = []
    if nums:
        parts.append("关键数字：" + "、".join(nums))
    if cites:
        parts.append("引用：" + "、".join(cites))
    return "\n".join(parts)


@dataclass
class CompactionResult:
    messages: list[dict]
    summary: str
    dropped: int
    before_tokens: int
    after_tokens: int


def number_recall(source: str, summary: str) -> tuple[int, int]:
    """数字保留率代理指标：源文本数字在摘要中的命中数/总数。"""
    nums = re.findall(r"\d+(?:\.\d+)?", source or "")
    if not nums:
        return (0, 0)
    hits = sum(1 for n in nums if n in (summary or ""))
    return (hits, len(nums))


def _line(m: dict) -> str:
    role = str(m.get("role") or "user")
    content = str(m.get("content") or "").strip().replace("\n", " ")
    if not content:
        return ""
    prefix = {"user": "用户", "assistant": "助手", "system": "系统"}.get(role, role)
    return f"- {prefix}：{content[:160]}"


def compact_messages(messages: list[dict], *, budget_tokens: int,
                     keep_recent: int = KEEP_RECENT_DEFAULT,
                     summary_max_chars: int = SUMMARY_MAX_CHARS) -> CompactionResult:
    """超预算时把较早对话压成确定性摘要；保留最近消息与全部 tool 消息。"""
    before = sum(estimate_tokens(str(m.get("content") or "")) for m in messages)
    if before <= budget_tokens or len(messages) <= keep_recent:
        return CompactionResult(messages, "", 0, before, before)

    cut = max(0, len(messages) - keep_recent)
    # 不把 assistant 的 tool_calls 与其后的 tool 结果拆开：cut 落在 tool 上时向前回退
    while cut > 0 and messages[cut].get("role") == "tool":
        cut -= 1
    if cut <= 0:
        return CompactionResult(messages, "", 0, before, before)

    older, recent = messages[:cut], messages[cut:]
    lines = [x for x in (_line(m) for m in older) if x]
    facts = _facts(older)
    # 事实清单放尾部：只保留尾部 N 字符时先丢叙述、不丢数字/引用（W2 保留率口径）
    body = "\n".join(lines)
    if facts:
        body = f"{body}\n{facts}"
    summary = ("更早对话摘要：\n" + body)[-summary_max_chars:]
    compacted = ([{"role": "system", "content": f"[上下文压缩] {summary}"}] if summary else []) + recent
    after = sum(estimate_tokens(str(m.get("content") or "")) for m in compacted)
    if after >= before:  # 压缩反而变大：保持原样（不为了压缩而压缩）
        return CompactionResult(messages, "", 0, before, before)
    return CompactionResult(compacted, summary, len(older), before, after)


def rehydrate_block(*, plan: str | None = None, tools: list[str] | None = None,
                    open_questions: list[str] | None = None) -> str:
    """压缩后重注入：当前计划/可用工具/未回答问题（只放必要状态，不重复历史）。"""
    parts: list[str] = []
    if plan:
        parts.append(f"当前计划：\n{plan}")
    if tools:
        parts.append("可用工具：" + "、".join(tools[:30]))
    if open_questions:
        parts.append("未回答问题：\n" + "\n".join(f"- {q}" for q in open_questions[:5]))
    return "\n\n".join(parts)


__all__ = ["CompactionResult", "compact_messages", "number_recall", "rehydrate_block"]
