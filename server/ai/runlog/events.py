"""事件定义：kind 闭集（契约 CONTRACTS §3.10a）+ 冻结事实 + JSON-native 边界断言。

payload 约定：只存 digest（sha256 前 16 位）与小体量结构化字段；大产物一律走
`ARTIFACT_WRITTEN` 指针事件；密级正文不进事件。kind 新增须契约主版本递增。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime


class EventPayloadNotJsonNative(TypeError):
    """payload 含非 JSON 原生对象（datetime/Decimal/set/自定义类型……）。

    对齐 prodagent `file_store.py:19`：拒绝 live 对象悄悄变 repr——`default=str`
    的静默兜底会让重放折叠出的状态与写入时语义不一致（金额类字段尤其失真）。
    调用方必须显式转换（`str(Decimal)` / `.isoformat()`）。
    """


# kind v2 闭集（20 种；CONTRACTS §3.10a；v2 扩容：HM2/HM4/HM5/HM6/HM9，见
# docs/design/AI_HARNESS_MIGRATION_DESIGN.md §2——留痕补强与并行结算）
KIND_RUN_STARTED = "RUN_STARTED"
KIND_RUN_COMPLETED = "RUN_COMPLETED"
KIND_RUN_FAILED = "RUN_FAILED"
KIND_RUN_INTERRUPTED = "RUN_INTERRUPTED"
KIND_RUN_RESUMED = "RUN_RESUMED"
KIND_INTENT_CLASSIFIED = "INTENT_CLASSIFIED"
KIND_INTENT_VERIFIED = "INTENT_VERIFIED"
KIND_PROPOSAL_CREATED = "PROPOSAL_CREATED"
KIND_TOOL_CALLED = "TOOL_CALLED"
KIND_TOOL_RESULT = "TOOL_RESULT"
KIND_PLAN_LIFECYCLE = "PLAN_LIFECYCLE"
KIND_DELEGATION = "DELEGATION"
KIND_ARTIFACT_WRITTEN = "ARTIFACT_WRITTEN"
KIND_EVAL_VERDICT = "EVAL_VERDICT"
KIND_STATE_DELTA = "STATE_DELTA"
# —— v2 扩容（AI_HARNESS_MIGRATION_DESIGN）——
KIND_LLM_ATTEMPT = "LLM_ATTEMPT"            # HM5：每次模型 attempt（成功/重试/失败）单独留痕
KIND_REQUEST_HEADER = "REQUEST_HEADER"      # HM6：请求装配指纹（route_key/工具 schema 集/预算参数）
KIND_STREAM_INTERRUPTED = "STREAM_INTERRUPTED"  # HM9：流式中断定格（已交付前缀口径）
KIND_LOOP_BREAK = "LOOP_BREAK"              # HM4：同参重复调用超限熔断
KIND_FANOUT_SETTLE = "FANOUT_SETTLE"        # HM2：并行委派波次结算
# —— v3 扩容（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §3.1/§3.2）——
KIND_PLAN_STEP = "PLAN_STEP"                # CC6：任务计划步骤状态变化
KIND_QUESTION_ASKED = "QUESTION_ASKED"      # CC7：run 内提问（挂起等人）
KIND_QUESTION_ANSWERED = "QUESTION_ANSWERED"  # CC7：用户回答并恢复

EVENT_KINDS: frozenset[str] = frozenset({
    KIND_RUN_STARTED, KIND_RUN_COMPLETED, KIND_RUN_FAILED, KIND_RUN_INTERRUPTED,
    KIND_RUN_RESUMED, KIND_INTENT_CLASSIFIED, KIND_INTENT_VERIFIED, KIND_PROPOSAL_CREATED,
    KIND_TOOL_CALLED, KIND_TOOL_RESULT, KIND_PLAN_LIFECYCLE, KIND_DELEGATION,
    KIND_ARTIFACT_WRITTEN, KIND_EVAL_VERDICT, KIND_STATE_DELTA,
    KIND_LLM_ATTEMPT, KIND_REQUEST_HEADER, KIND_STREAM_INTERRUPTED,
    KIND_LOOP_BREAK, KIND_FANOUT_SETTLE,
    KIND_PLAN_STEP, KIND_QUESTION_ASKED, KIND_QUESTION_ANSWERED,
})


def _reject_non_native(obj: object) -> str:
    raise EventPayloadNotJsonNative(
        f"事件 payload 含非 JSON 原生对象 {type(obj).__name__}；请显式序列化"
        "（str(Decimal) / isoformat()）后再写入——静默 repr 化会让重放失真（M10）")


def assert_json_native(payload: dict) -> None:
    """JSON-native 边界断言（M10）：非原生对象即抛错，不做 default=str 兜底。"""
    json.dumps(payload, ensure_ascii=False, allow_nan=False, default=_reject_non_native)


def args_digest(args: dict | list | str | None) -> str:
    """入参/结果摘要：sha256 前 16 位（事件流是决策轨迹，不是数据副本）。"""
    import hashlib

    blob = json.dumps(args or {}, ensure_ascii=False, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()[:16]


@dataclass(frozen=True)
class Event:
    """一次事实（冻结）：live 提交与 replay 折叠共用同一形状。"""

    seq: int
    run_id: int
    tenant_id: int
    kind: str
    payload: dict = field(default_factory=dict)
    trace_id: str = ""
    parent_run_id: int | None = None
    ts: datetime | None = None

    def __post_init__(self) -> None:
        if self.kind not in EVENT_KINDS:
            raise ValueError(f"未知事件 kind: {self.kind}（闭集见 CONTRACTS §3.10a）")
        assert_json_native(self.payload)


__all__ = ["Event", "EventPayloadNotJsonNative", "assert_json_native", "args_digest",
           "EVENT_KINDS", "KIND_RUN_STARTED", "KIND_RUN_COMPLETED", "KIND_RUN_FAILED",
           "KIND_RUN_INTERRUPTED", "KIND_RUN_RESUMED", "KIND_INTENT_CLASSIFIED",
           "KIND_INTENT_VERIFIED", "KIND_PROPOSAL_CREATED", "KIND_TOOL_CALLED",
           "KIND_TOOL_RESULT", "KIND_PLAN_LIFECYCLE", "KIND_DELEGATION",
           "KIND_ARTIFACT_WRITTEN", "KIND_EVAL_VERDICT", "KIND_STATE_DELTA",
           "KIND_LLM_ATTEMPT", "KIND_REQUEST_HEADER", "KIND_STREAM_INTERRUPTED",
           "KIND_LOOP_BREAK", "KIND_FANOUT_SETTLE",
           "KIND_PLAN_STEP", "KIND_QUESTION_ASKED", "KIND_QUESTION_ANSWERED"]
