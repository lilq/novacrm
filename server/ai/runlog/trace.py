"""父子 Run 因果树（M6）：`ai_run_events` 事件流的又一投影——零额外采集成本。

对齐 prodagent `trace.py:59`：每个事件自带 run_id/parent_id，按 run 分组拼成
Span 树。v1 单 run 树 + DELEGATION 事件的子 run 挂载（子 run 自身的事件经
`load_events` 由调用方并入 children）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ai.runlog.events import Event


@dataclass
class Span:
    """一个渲染节点：kind + 起止 + 关键摘要（payload 原样透出，前端自行投影）。"""

    seq: int
    kind: str
    ts: object | None = None
    duration_ms: int | None = None
    run_id: int = 0
    parent_run_id: int | None = None
    payload: dict = field(default_factory=dict)
    children: list["Span"] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "seq": self.seq, "kind": self.kind, "ts": str(self.ts) if self.ts else None,
            "duration_ms": self.duration_ms, "run_id": self.run_id,
            "parent_run_id": self.parent_run_id, "payload": self.payload,
            "children": [c.to_dict() for c in self.children],
        }


def _build_spans(events: list[Event], children: dict[int, list[Event]]) -> list[Span]:
    spans: list[Span] = []
    for ev in events:
        # duration = 相邻事件时间差（波次屏障语义：步进即结算）
        duration_ms = None
        if ev.ts is not None and spans and spans[-1].ts is not None:
            duration_ms = int((ev.ts - spans[-1].ts).total_seconds() * 1000)
        span = Span(seq=ev.seq, kind=ev.kind, ts=ev.ts, duration_ms=duration_ms,
                    run_id=ev.run_id, parent_run_id=ev.parent_run_id, payload=ev.payload)
        # 委派子 run：并入 DELEGATION 节点（子 run 自身事件作为 children 投影）
        if ev.kind == "DELEGATION":
            child_id = (ev.payload or {}).get("child_run_id")
            if child_id and int(child_id) in children:
                span.children = _build_spans(children[int(child_id)], children)
        spans.append(span)
    return spans


def build_trace(events: list[Event], *, children: dict[int, list[Event]] | None = None) -> dict:
    """事件流 → 因果树。

    children: {child_run_id: 子 run 事件}——委派子 run 的事件并入父树的
    DELEGATION 节点（父树保持 1:1 投影不聚合丢失）。
    """
    children = children or {}
    spans = _build_spans(events, children)

    return {"run_id": events[0].run_id if events else 0,
            "tenant_id": events[0].tenant_id if events else 0,
            "trace_id": events[0].trace_id if events else "",
            "span_count": len(events),
            "spans": [s.to_dict() for s in spans]}


__all__ = ["Span", "build_trace"]
