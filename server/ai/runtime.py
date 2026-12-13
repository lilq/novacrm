"""Agent 运行时协议与契约（W2.1；AI_DESIGN §3.1/§3.2 落成真实 Python 类）。

此前这些只是设计文档里的签名。本模块提供框架无关的最小实体：
- `AgentId` 编制；`TaskCard`（M0→子 Agent 的任务契约）；`RunContext`（一次运行的授权上下文）；
- `AgentResult`（统一结果；`confidence` 由**代码**回填，不采信模型自报，AI_DESIGN〔R30〕）；
- `AgentRunner` 协议（框架适配唯一接缝；本仓库默认实现见 `ai/runners/single_step.py`）。

约束：本模块只依赖 pydantic 与标准库，不 import modules/（分层红线）。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol, runtime_checkable
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class AgentId(StrEnum):
    M0 = "m0_copilot"
    A1 = "a1_lead"
    A2 = "a2_establish"
    A3 = "a3_project"
    A4 = "a4_intel"
    A5 = "a5_bid"
    A6 = "a6_approval"
    A7 = "a7_analyst"
    A8 = "a8_coach"
    A9 = "a9_ops"
    JUDGE = "a_eval_judge"


class ObjRef(BaseModel):
    """对象引用（id+type，不内联大对象，AI_DESIGN §3.2）。"""

    obj_type: str
    obj_id: str


class SkillRef(BaseModel):
    skill_id: str
    version: str = "v1"


class Budget(BaseModel):
    max_turns: int = 8
    max_total_tokens: int = 120_000
    timeout_s: float | None = None
    max_writes: int = 0


class AcceptanceSpec(BaseModel):
    result_schema: str | None = None
    require_citations: bool = True


class TaskCard(BaseModel):
    """M0 与子 Agent 之间的任务契约（AI_DESIGN §3.2）。"""

    task_id: UUID = Field(default_factory=uuid4)
    tenant_id: int
    origin: Literal["event", "user", "agent"] = "user"
    event_type: str | None = None
    assignee: AgentId
    goal: str
    context_refs: list[ObjRef] = Field(default_factory=list)
    skill: SkillRef
    budget: Budget = Field(default_factory=Budget)
    acceptance: AcceptanceSpec = Field(default_factory=AcceptanceSpec)
    queue_class: Literal["interactive", "standard", "batch"] = "standard"
    priority: int = 5
    deadline: datetime | None = None
    trace_id: str
    slim_context: bool = False


class MemoryScope(BaseModel):
    scope_type: str = "project"
    refs: list[ObjRef] = Field(default_factory=list)


class RunContext(BaseModel):
    """一次运行的授权上下文（AI_DESIGN §3.1）。"""

    tenant_id: int
    actor_user_id: int | None = None
    system_proxy: bool = False
    autonomy_level: Literal["L0", "L1"] = "L0"
    task: TaskCard
    memory_scope: MemoryScope = Field(default_factory=MemoryScope)
    locale: str = "zh-CN"
    # 〔阶段 3.1〕run 归因：网关记账（llm_calls.run_id）与 agent_runs 对齐的入口。
    # 不传则网关自生成——但那样同一 run 的多次调用无法 join 回 agent_runs。
    run_id: int | None = None


class AgentResult(BaseModel):
    """统一结果；`confidence` 由代码计算回填（不采信模型自报，〔R30〕）。

    阶段 3.1：补齐调用点实际读取的观测字段——此前 11 处读 `.endpoint_id`、7 处读
    `.latency_ms`、4 处读 `.first_token_ms`、2 处读 `.evidence_tier`/`.cost`，
    而 AgentResult 根本没有这些列，切 runner 后只能赋 None。
    """

    agent_id: str
    ok: bool
    content: str = ""
    data: dict | None = None
    citations: list[dict] = Field(default_factory=list)
    confidence: float = 0.0
    needs_human_reason: str | None = None
    degraded: bool = False
    tool_calls: list[dict] | None = None
    model: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    turns: int = 0
    trace_id: str | None = None
    endpoint_id: str | None = None
    latency_ms: int | None = None
    first_token_ms: int | None = None
    evidence_tier: str | None = None
    cost: float | None = None
    # CC7：run 内提问挂起（suspended=True 时 pending_question 为问题卡数据；
    # 调用方据此把 run 标 suspended 并落 AgentRun.context，答案 API 恢复）
    suspended: bool = False
    pending_question: dict | None = None


def compute_confidence(*, required_fields: list[str], data: dict | None,
                       citations: list[dict], degraded: bool) -> float:
    """代码侧置信度（〔R30〕）：必填齐全度 + 引用命中，降级打折；模型自报值一律不用。"""
    if not data:
        return 0.0
    fields = required_fields or [k for k in data.keys() if k != "citations"]
    if not fields:
        return 0.0
    present = sum(1 for f in fields if data.get(f) not in (None, "", [], {}))
    completeness = present / len(fields)
    citation = 1.0 if citations else 0.0
    score = 0.6 * completeness + 0.4 * citation
    if degraded:
        score *= 0.7
    return round(max(0.0, min(1.0, score)), 3)


@runtime_checkable
class AgentRunner(Protocol):
    """框架适配的唯一接缝（AI_DESIGN §3.1）：每种框架一个实现文件。"""

    agent_id: str

    async def run(self, skill: SkillRef, ctx: RunContext) -> AgentResult: ...


__all__ = [
    "AgentId", "ObjRef", "SkillRef", "Budget", "AcceptanceSpec", "TaskCard",
    "MemoryScope", "RunContext", "AgentResult", "AgentRunner", "compute_confidence",
]
