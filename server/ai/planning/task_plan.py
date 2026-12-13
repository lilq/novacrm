"""CC6 任务计划 schema 与校验（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §3.1）。

`TaskPlan` 是**只读探索产出的执行计划**，不是写入 Plan：它告诉人「打算按什么步骤做」，
批准后创建新的执行 run；真正的业务写入仍逐笔走 `plan_service` 的 ai_plan 人确认。
本模块只做确定性解析/校验（零模型、无 IO），可在单测与批准接口复用。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

MAX_STEPS = 12
MAX_STEP_TOOLS = 8
RISKS = ("low", "medium", "high")


class PlanValidationError(ValueError):
    """计划不完整/越界：批准前必须拒绝（空计划/缺工具/缺预期产物）。"""


@dataclass
class PlanStep:
    seq: int
    title: str
    tool_ids: list[str]
    expected_output: str
    risk: str = "low"
    cost_estimate: int | None = None


@dataclass
class TaskPlan:
    goal: str
    steps: list[PlanStep]
    acceptance: str = ""
    rollback: str = ""
    assumptions: list[str] = field(default_factory=list)


def _text(value: object, name: str, *, limit: int, required: bool = True) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise PlanValidationError(f"{name} 不能为空")
    if len(text) > limit:
        raise PlanValidationError(f"{name} 超过 {limit} 字")
    return text


def parse_plan(data: object) -> TaskPlan:
    """严格校验模型产出的计划 JSON；任何缺项都拒绝（fail-closed）。"""
    if not isinstance(data, dict):
        raise PlanValidationError("计划必须是 JSON 对象")
    goal = _text(data.get("goal"), "goal", limit=500)
    raw_steps = data.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise PlanValidationError("计划步骤不能为空")
    if len(raw_steps) > MAX_STEPS:
        raise PlanValidationError(f"计划步骤最多 {MAX_STEPS} 步")
    steps: list[PlanStep] = []
    for i, raw in enumerate(raw_steps, 1):
        if not isinstance(raw, dict):
            raise PlanValidationError(f"步骤 {i} 必须是对象")
        title = _text(raw.get("title"), f"步骤 {i} title", limit=200)
        tool_ids = raw.get("tool_ids")
        if not isinstance(tool_ids, list) or not tool_ids:
            raise PlanValidationError(f"步骤 {i} 缺 tool_ids（计划必须声明要用哪些工具）")
        if len(tool_ids) > MAX_STEP_TOOLS:
            raise PlanValidationError(f"步骤 {i} tool_ids 超过 {MAX_STEP_TOOLS} 个")
        cleaned = [_text(t, f"步骤 {i} tool_id", limit=64) for t in tool_ids]
        expected = _text(raw.get("expected_output"), f"步骤 {i} expected_output", limit=300)
        risk = str(raw.get("risk") or "low").strip().lower()
        if risk not in RISKS:
            raise PlanValidationError(f"步骤 {i} risk 只允许 {'/'.join(RISKS)}")
        cost = raw.get("cost_estimate")
        if cost is not None:
            try:
                cost = max(0, int(cost))
            except (TypeError, ValueError) as exc:
                raise PlanValidationError(f"步骤 {i} cost_estimate 必须是整数") from exc
        steps.append(PlanStep(seq=i, title=title, tool_ids=cleaned,
                              expected_output=expected, risk=risk, cost_estimate=cost))
    assumptions = data.get("assumptions") or []
    if not isinstance(assumptions, list) or not all(isinstance(x, str) for x in assumptions):
        raise PlanValidationError("assumptions 必须是字符串列表")
    return TaskPlan(
        goal=goal, steps=steps,
        acceptance=_text(data.get("acceptance"), "acceptance", limit=500, required=False),
        rollback=_text(data.get("rollback"), "rollback", limit=500, required=False),
        assumptions=[x.strip()[:200] for x in assumptions if x.strip()][:10],
    )


def plan_to_dict(plan: TaskPlan) -> dict:
    return asdict(plan)


def validate_plan_json(plan_json: object) -> TaskPlan:
    """批准前复核（DB 存量也按同一 schema 再校验一次，防止旧数据/手工改库绕过）。"""
    return parse_plan(plan_json)


PLANNER_SYSTEM_PROMPT = (
    "你是 NovaCRM 的任务规划器。只做只读探索与计划，不执行任何写操作。\n"
    "根据用户目标与可用工具，输出一个 JSON 计划（不要输出其他文字）：\n"
    '{"goal":"...","steps":[{"seq":1,"title":"...","tool_ids":["..."],'
    '"expected_output":"...","risk":"low|medium|high","cost_estimate":1}],'
    '"acceptance":"...","rollback":"...","assumptions":["..."]}\n'
    "约束：1-12 步；每步必须有 tool_ids 与 expected_output；写操作单独列步骤并标 risk=high；"
    "不得编造工具名；不得把未查询到的数据写成结论。"
)


__all__ = ["PlanValidationError", "PlanStep", "TaskPlan", "parse_plan", "plan_to_dict",
           "validate_plan_json", "PLANNER_SYSTEM_PROMPT", "MAX_STEPS", "MAX_STEP_TOOLS"]
