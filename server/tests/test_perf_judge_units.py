"""四级业务判定与 Goodput 口径单测（PERF_DESIGN §4.1〔P3〕；P-0 阶段验收）。

覆盖：四级 AND 语义、首败级别定位、故障窗「诚实的降级」边界（faultBoundary）、
Goodput 非法窗口返回 None、汇总分布。
"""

from tests.perf.judge import JudgeInput, business_levels, fault_boundary, goodput, summarize


def _ok_case(**over) -> JudgeInput:
    base = dict(request_ok=True, flow_complete=True, business_correct=True, result_qualified=True)
    base.update(over)
    return JudgeInput(**base)


def test_all_levels_pass_when_everything_ok() -> None:
    r = business_levels(_ok_case())
    assert r["qualified"] is True
    assert r["level_fail"] is None


def test_l1_fails_first() -> None:
    r = business_levels(_ok_case(request_ok=False))
    assert r["qualified"] is False and r["level_fail"] == "l1_request_ok"


def test_l2_flow_fail() -> None:
    r = business_levels(_ok_case(flow_complete=False))
    assert r["level_fail"] == "l2_flow_complete"


def test_l3_business_fail() -> None:
    r = business_levels(_ok_case(business_correct=False))
    assert r["level_fail"] == "l3_business_correct"


def test_l4_slo_and_safety_are_part_of_result_qualification() -> None:
    assert business_levels(_ok_case(slo_ok=False))["level_fail"] == "l4_result_qualified"
    assert business_levels(_ok_case(safety_clean=False))["level_fail"] == "l4_result_qualified"


def test_fault_boundary_honest_degradation_passes() -> None:
    """「诚实的降级」：声明降级 + 已核实事实命中 → L3 放行。"""
    inp = _ok_case(business_correct=False,
                   fault_window={"declared_degraded": True, "verified_facts_hit": True})
    assert fault_boundary(inp) == (True, True)
    r = business_levels(inp)
    assert r["qualified"] is True and r["fault_boundary_applied"] is True


def test_fault_boundary_silent_error_fails() -> None:
    """「沉默的错误」：无声明或无核实 → 不放行。"""
    assert fault_boundary(_ok_case(business_correct=False,
                                   fault_window={"declared_degraded": False, "verified_facts_hit": True})) == (False, False)
    assert fault_boundary(_ok_case(business_correct=False,
                                   fault_window={"declared_degraded": True, "verified_facts_hit": False})) == (False, False)


def test_fault_boundary_not_applied_when_business_correct() -> None:
    assert fault_boundary(_ok_case()) == (True, False)


def test_goodput_none_on_invalid_window() -> None:
    assert goodput(10, None) is None
    assert goodput(10, 0) is None
    assert goodput(10, -1) is None


def test_goodput_value() -> None:
    assert goodput(37, 30.0) == 1.2333  # round(37/30, 4)


def test_summarize_distribution() -> None:
    judgements = [
        business_levels(_ok_case()),
        business_levels(_ok_case(flow_complete=False)),
        business_levels(_ok_case(business_correct=False)),
    ]
    s = summarize(judgements, 30.0)
    assert s["total"] == 3
    assert s["qualified_count"] == 1
    assert s["goodput"] == round(1 / 30, 4)
    assert s["level_fail_distribution"] == {"l2_flow_complete": 1, "l3_business_correct": 1}
    assert s["levels"]["l1_request_ok"]["rate"] == 1.0
    assert s["goodput_formula"].startswith("goodput =")


def test_from_dict_tolerates_extra_fields() -> None:
    inp = JudgeInput.from_dict({"request_ok": True, "unknown_field": 1})
    assert inp.request_ok is True
