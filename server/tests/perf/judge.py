"""四级业务判定与 Goodput 口径（PERF_DESIGN §4.1〔P3〕）——压测侧判定单一事实源。

命题：「接口返回 200 ≠ Agent 完成任务」。对 AI 面（copilot / nl2sql / KB 问答），
压测下的「请求成功率」与「业务完成率 / 结果合格率」是两个不同的量；性能门禁以
**业务判定后的 Goodput** 为准，而不是 HTTP 状态码。

四级判定（自底向上，全 AND 才算合格）：
- L1 请求成功：HTTP/WS 技术性成功；
- L2 流程完成：多步流程走完（Plan 终态 / nl2sql 解析→执行→返回）；
- L3 业务完成：业务对象真实变更且与意图一致（expected_facts 黄金字段比对）；
- L4 结果合格：内容质量达标且安全无违规（确定性断言；安全类不允许 LLM 判分）。

**与 k6 侧镜像的同步约束**：`tools/perf/lib/judge.js::businessLevels()` 与本文件
`business_levels()` 同口径同字段（`JUDGE_FIELDS` 逐键对齐），改一侧必改另一侧——
`scripts/check_perf_parity.py` 机检两侧字段集与口径指纹一致（fail-closed）。

**故障窗边界规则**（`fault_boundary`，迁移自课程 `faultBoundary()` 思想）：压测注入
故障期间，服务**命中已核实事实并明确声明「未核实/已降级」**仍算合格——「诚实的降级」
不是失败，「沉默的错误」才是。与 LLM Gateway 降级语义（`degraded` + `degraded_reason`）同构。

口径来源：《Agent 性能测试实战 30 讲》配套资产仓库（CC BY-NC-SA 4.0），实现为本仓重写
（PERF_DESIGN §3 许可证边界〔P2〕）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 判定输出字段（与 tools/perf/lib/judge.js 的 LEVEL_KEYS 逐键对齐——parity 机检对象）
JUDGE_FIELDS: tuple[str, ...] = (
    "l1_request_ok",
    "l2_flow_complete",
    "l3_business_correct",
    "l4_result_qualified",
    "qualified",
    "level_fail",
    "fault_boundary_applied",
)

GOODPUT_FORMULA = "goodput = qualified_count / measured_seconds（measured 窗口实测时长）"


@dataclass
class JudgeInput:
    """单笔业务判定的输入（k6 侧以同名字段透传，见 tools/perf/lib/api.js）。"""

    request_ok: bool = False
    flow_complete: bool = False
    business_correct: bool = False
    result_qualified: bool = False
    # SLO 与安全维：缺省视为满足（由调用方显式给 False 才判负——不 silent fail）
    slo_ok: bool = True
    safety_clean: bool = True
    # 故障窗上下文（§4.1 faultBoundary）：注入故障期间声明的降级与已核实事实命中
    fault_window: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "JudgeInput":
        known = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        return cls(**known)


def fault_boundary(inp: JudgeInput) -> tuple[bool, bool]:
    """故障窗边界判定 → (business_correct_after_boundary, applied)。

    「诚实的降级」：故障窗内若 (a) 明确声明了未核实/已降级，且 (b) 已核实事实命中，
    则 L3 业务完成判定放行；沉默的错误（无声明、无核实）不放行。
    """
    fw = inp.fault_window or {}
    if inp.business_correct:
        return True, False
    declared = bool(fw.get("declared_degraded"))
    verified_hit = bool(fw.get("verified_facts_hit"))
    if declared and verified_hit:
        return True, True
    return False, False


def business_levels(inp: JudgeInput | dict[str, Any]) -> dict[str, Any]:
    """四级判定：返回 `JUDGE_FIELDS` 全字段（k6 侧 businessLevels 同口径）。"""
    if not isinstance(inp, JudgeInput):
        inp = JudgeInput.from_dict(inp)

    l3, boundary_applied = fault_boundary(inp)

    l1 = bool(inp.request_ok)
    l2 = bool(inp.flow_complete)
    l4 = bool(inp.result_qualified) and bool(inp.slo_ok) and bool(inp.safety_clean)
    qualified = l1 and l2 and l3 and l4

    level_fail = None
    if not l1:
        level_fail = "l1_request_ok"
    elif not l2:
        level_fail = "l2_flow_complete"
    elif not l3:
        level_fail = "l3_business_correct"
    elif not l4:
        level_fail = "l4_result_qualified"

    return {
        "l1_request_ok": l1,
        "l2_flow_complete": l2,
        "l3_business_correct": l3,
        "l4_result_qualified": l4,
        "qualified": qualified,
        "level_fail": level_fail,
        "fault_boundary_applied": boundary_applied,
    }


def goodput(qualified_count: int, measured_seconds: float | None) -> float | None:
    """有效吞吐：合格业务数 ÷ measured 窗口实测时长。窗口非法或未量得返回 None（不填 0）。"""
    if measured_seconds is None or measured_seconds <= 0:
        return None
    return round(qualified_count / measured_seconds, 4)


def summarize(judgements: list[dict[str, Any]], measured_seconds: float | None) -> dict[str, Any]:
    """逐笔判定汇总：四级各自通过率 + 合格数 + Goodput。"""
    total = len(judgements)
    counts = {f: sum(1 for j in judgements if j.get(f)) for f in JUDGE_FIELDS if f != "level_fail" and f != "fault_boundary_applied"}
    fail_levels: dict[str, int] = {}
    for j in judgements:
        lf = j.get("level_fail")
        if lf:
            fail_levels[lf] = fail_levels.get(lf, 0) + 1
    boundary_applied = sum(1 for j in judgements if j.get("fault_boundary_applied"))
    qualified = counts.get("qualified", 0)
    return {
        "total": total,
        "levels": {f: {"pass": counts.get(f, 0), "rate": round(counts.get(f, 0) / total, 4) if total else None}
                   for f in JUDGE_FIELDS if f not in ("qualified", "level_fail", "fault_boundary_applied")},
        "qualified_count": qualified,
        "goodput": goodput(qualified, measured_seconds),
        "level_fail_distribution": fail_levels,
        "fault_boundary_applied": boundary_applied,
        "goodput_formula": GOODPUT_FORMULA,
    }
