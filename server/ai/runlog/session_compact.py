"""HM10 LLM 压缩（可选，默认 off；AI_HARNESS_MIGRATION_DESIGN §3.2）。

与项目「确定性优先」哲学的关系：LLM 摘要不是替代而是可选增强——
- off（默认）：确定性摘要（working_memory/_compact 同口径），主线行为与现状完全等价；
- shadow：确定性摘要照常生效（live），LLM 摘要并行产出只做质量对比——指标落
  `var/session_summary_shadow.jsonl`（金额/数字要点保留率对比 + 时延），不进派生面；
- on：LLM 摘要生效（producer=llm），失败回落确定性摘要（fail-safe）；调用照常
  经 llm_gateway（shadow 档 kind=shadow 记账走 platform 池，不吃租户配额）。

崩溃安全：摘要是单事件原子提交（SESSION_SUMMARY 一行）——不存在"半个摘要"，
无需 dsh compaction 的日志括号锁（该锁解决的是多事件压缩的半途而废检测；
单事件原子化后孤儿不可能存在，语义等价且更简单）。
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from ai.runlog.session_recorder import (
    KIND_SESSION_SUMMARY, SessionEvent, SessionEventRecorder,
)

SUMMARY_FLAG = "ff_session_compact_summarize"
METRICS_PATH = Path("var/session_summary_shadow.jsonl")

_SUMMARY_SYSTEM = (
    "你是 CRM 会话摘要器。把给定对话历史压缩成要点摘要，只保留：用户诉求与纠正、"
    "承诺与待办、金额与数字、客户明确拒绝或接受的条件。不得新增事实；不得遗漏任何数字；"
    "输出不超过 600 字。"
)


def _number_recall(source: str, summary: str) -> tuple[int, int]:
    """数字要点保留率代理指标：源文本中的数字在摘要中的命中率（分子/分母）。"""
    nums = re.findall(r"\d+(?:\.\d+)?", source or "")
    if not nums:
        return (0, 0)
    hits = sum(1 for n in nums if n in (summary or ""))
    return (hits, len(nums))


async def _resolve_backend(tenant_id: int, flag_reader) -> str:
    from ai.runners.dispatch import resolve_backend

    value = None
    if flag_reader is not None:
        try:
            value = await flag_reader(tenant_id, SUMMARY_FLAG)
        except Exception:  # noqa: BLE001
            value = None
    return resolve_backend(value, os.getenv("NOVA_SUMMARIZE_BACKEND", "off"))


def _shadow_range(events: list[SessionEvent], *, max_messages: int = 40,
                  keep_recent: int = 12) -> list[SessionEvent]:
    """与 compact_if_needed 同口径：消息类事件超阈值时返回被压缩的旧区间。"""
    msgs = [e for e in events
            if e.kind in ("USER_MESSAGE", "ASSISTANT_MESSAGE", "SYSTEM_NOTE")]
    if len(msgs) <= max_messages:
        return []
    return msgs[:-keep_recent]


async def _llm_summarize(*, tenant_id: int, source_text: str, backend: str) -> tuple[str | None, int]:
    from infra.model_call import call_model  # 架构红线：业务侧统一经 model_call 适配层（check_architecture）

    t0 = time.perf_counter()
    try:
        res = await call_model(
            tenant_id=tenant_id, route_key="chat.assistant",
            system=_SUMMARY_SYSTEM, user_content=source_text,
            max_tokens=600, temperature=0.2,
            kind=("shadow" if backend == "shadow" else None),
        )
        return (getattr(res, "content", "") or "").strip(), int((time.perf_counter() - t0) * 1000)
    except Exception:  # noqa: BLE001
        return None, int((time.perf_counter() - t0) * 1000)


def _record_shadow_metrics(entry: dict) -> None:
    try:
        METRICS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with METRICS_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass  # 对比指标是观测面，落盘失败不阻断


async def maybe_compact(recorder: SessionEventRecorder, *, tenant_id: int,
                        flag_reader=None, max_messages: int = 40,
                        keep_recent: int = 12) -> SessionEvent | None:
    """压缩统一入口（routes finally 调用；替代直接调 compact_if_needed）。

    - off：确定性摘要生效（现状语义）；
    - shadow：确定性摘要生效 + LLM 摘要并行对比（指标落盘，不进派生面）；
    - on：LLM 摘要生效（producer=llm），失败回落确定性摘要。
    """
    backend = await _resolve_backend(tenant_id, flag_reader)
    if backend == "off":
        return await recorder.compact_if_needed(max_messages=max_messages,
                                                keep_recent=keep_recent)

    from ai.runlog.session_fold import build_deterministic_summary

    events = await recorder.load_events()
    older = _shadow_range(events, max_messages=max_messages, keep_recent=keep_recent)
    if not older:
        return None
    prior = [e for e in events if e.kind == KIND_SESSION_SUMMARY
             and (e.payload or {}).get("shadowed", {}).get("end_seq", -1) < older[0].seq]
    prior_texts = [str((e.payload or {}).get("summary") or "") for e in prior]
    items = [((e.payload or {}).get("role") or "user", str((e.payload or {}).get("content") or ""))
             for e in older]
    det_summary = build_deterministic_summary(items, prior_texts=prior_texts)
    source_text = "\n".join(f"{('用户' if r == 'user' else ('助手' if r == 'assistant' else '系统'))}：{c[:400]}"
                            for r, c in items)
    start_seq, end_seq = older[0].seq, older[-1].seq

    llm_summary, latency_ms = await _llm_summarize(
        tenant_id=tenant_id, source_text=source_text, backend=backend)

    if backend == "shadow":
        det_hits, det_total = _number_recall(source_text, det_summary)
        llm_hits, llm_total = _number_recall(source_text, llm_summary or "")
        _record_shadow_metrics({
            "ts": time.time(), "session_id": recorder.session_id,
            "backend": "shadow", "source_msgs": len(items),
            "det_chars": len(det_summary), "llm_chars": len(llm_summary or ""),
            "number_recall_det": (det_hits / det_total) if det_total else None,
            "number_recall_llm": (llm_hits / llm_total) if llm_total else None,
            "llm_latency_ms": latency_ms,
        })
        # shadow：确定性摘要照常 live（与 off 完全等价），LLM 结果只进对比指标
        return await recorder.append(KIND_SESSION_SUMMARY, {
            "summary": det_summary,
            "shadowed": {"start_seq": start_seq, "end_seq": end_seq},
            "producer": "deterministic",
        })

    # on：LLM 摘要生效；失败回落确定性摘要（fail-safe，不留空摘要）
    producer = "llm" if llm_summary else "deterministic"
    return await recorder.append(KIND_SESSION_SUMMARY, {
        "summary": llm_summary or det_summary,
        "shadowed": {"start_seq": start_seq, "end_seq": end_seq},
        "producer": producer,
        "llm_fallback": llm_summary is None,
    })


__all__ = ["SUMMARY_FLAG", "maybe_compact", "_number_recall"]
