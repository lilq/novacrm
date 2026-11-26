"""C-R06 SMQ 单测：schema 校验 / 确定性编译 / 列白名单（防模型造列）。"""
from __future__ import annotations

import pytest

from modules.nl2sql.smq import SMQ, SmqError, compile_smq, parse_smq


def test_parse_and_compile_happy_path():
    """合法 SMQ → 确定性 SQL（视图/列/过滤/排序/LIMIT 全落位）。"""
    smq = parse_smq({
        "view": "v_nl_opportunity", "metrics": [],
        "group_by": ["stage_code"],
        "filters": [{"column": "estimate_amount", "op": ">=", "value": 500}],
        "time_range": {"column": "created_at", "from": "2026-01-01", "to": "2026-12-31"},
        "order_by": {"column": "stage_code", "dir": "asc"}, "limit": 50,
    })
    sql = compile_smq(smq)
    assert 'FROM v_nl_opportunity' in sql
    assert '"stage_code"' in sql and "GROUP BY" in sql
    assert '"estimate_amount" >= 500' in sql
    assert '"created_at" >= \'2026-01-01\'' in sql
    assert "ORDER BY" in sql and "ASC" in sql and "LIMIT 50" in sql


def test_compile_rejects_unknown_column_and_view():
    """列白名单：模型造列/造视图 → SmqError（编译闸，guard 之前的最后防线）。"""
    smq = parse_smq({"view": "v_nl_opportunity", "group_by": ["not_a_column"]})
    with pytest.raises(SmqError):
        compile_smq(smq)
    smq2 = parse_smq({"view": "pg_catalog_tables", "group_by": []})
    with pytest.raises(SmqError):
        compile_smq(smq2)


def test_parse_rejects_non_json():
    with pytest.raises(SmqError):
        parse_smq("这不是 JSON")


def test_in_filter_and_like_paths():
    smq = parse_smq({
        "view": "v_nl_lead",
        "filters": [{"column": "status", "op": "in", "value": [0, 1]},
                    {"column": "project_name", "op": "like", "value": "幕墙"}],
    })
    sql = compile_smq(smq)
    assert "IN (0, 1)" in sql and "LIKE '%幕墙%'" in sql


def test_limit_rejected_beyond_1000():
    """limit 越界由 SMQ schema 拒（le=1000；编译层不再二次钳——钳位语义前置到校验面）。"""
    with pytest.raises(SmqError):
        parse_smq({"view": "v_nl_task", "limit": 50000})


# ── C-R06 收尾：metrics 聚合编译 / 排序约束 / guard 双保险 / EXPLAIN 判定 ──

def test_metric_aggregates_compile_deterministically():
    """metrics 聚合：count / sum:col / avg:col / 纯列名按口径分类（元→SUM、率→AVG、其余 COUNT）。"""
    sql = compile_smq(parse_smq({"view": "v_nl_opportunity", "metrics": ["count"],
                                 "group_by": ["stage_code"]}))
    assert 'COUNT(*) AS "count"' in sql and "GROUP BY \"stage_code\"" in sql
    sql = compile_smq(parse_smq({"view": "v_nl_opportunity", "metrics": ["sum:estimate_amount"],
                                 "group_by": ["stage_code"]}))
    assert 'SUM("estimate_amount") AS "sum:estimate_amount"' in sql
    sql = compile_smq(parse_smq({"view": "v_nl_opportunity", "metrics": ["estimate_amount"],
                                 "group_by": ["stage_code"]}))  # 口径「元」→ SUM
    assert 'SUM("estimate_amount") AS "estimate_amount"' in sql
    sql = compile_smq(parse_smq({"view": "v_nl_opportunity", "metrics": ["win_rate"],
                                 "group_by": ["stage_code"]}))  # 口径「率」→ AVG
    assert 'AVG("win_rate") AS "win_rate"' in sql
    sql = compile_smq(parse_smq({"view": "v_nl_task", "metrics": ["title"],
                                 "group_by": ["status"]}))  # 非金额非率 → COUNT
    assert 'COUNT("title") AS "title"' in sql


def test_order_by_metric_uses_aggregate_expr_and_rejects_ungrouped_column():
    """带分组时：排聚合指标用聚合表达式（PG 合法）；排未分组普通列确定性拒绝（不猜）。"""
    sql = compile_smq(parse_smq({"view": "v_nl_opportunity", "metrics": ["sum:estimate_amount"],
                                 "group_by": ["stage_code"],
                                 "order_by": {"column": "estimate_amount", "dir": "desc"}}))
    assert "ORDER BY SUM(\"estimate_amount\") DESC" in sql
    with pytest.raises(SmqError):
        compile_smq(parse_smq({"view": "v_nl_opportunity", "metrics": ["count"],
                               "group_by": ["stage_code"],
                               "order_by": {"column": "project_name", "dir": "desc"}}))
    with pytest.raises(SmqError):  # sum:/avg: 等显式前缀缺列名 → 拒
        compile_smq(parse_smq({"view": "v_nl_opportunity", "metrics": ["sum"]}))


def test_compiled_smq_passes_guard_double_insurance():
    """〔D29〕双保险回归：编译产物再过 guard.validate_and_rewrite 全绿（表名/函数/LIMIT 三闸）。"""
    from modules.nl2sql.guard import validate_and_rewrite

    cases = [
        {"view": "v_nl_opportunity", "metrics": ["sum:estimate_amount", "count"], "group_by": ["stage_code"],
         "filters": [{"column": "estimate_amount", "op": ">=", "value": 100}],
         "time_range": {"column": "created_at", "from": "2026-01-01", "to": "2026-12-31"},
         "order_by": {"column": "estimate_amount", "dir": "desc"}, "limit": 100},
        {"view": "v_nl_lead",
         "filters": [{"column": "status", "op": "in", "value": [0, 1]},
                     {"column": "project_name", "op": "like", "value": "幕墙"}]},
        {"view": "v_crm_quote_visible", "metrics": ["sum:amount", "count"],
         "filters": [{"column": "status", "op": "=", "value": 2}]},
    ]
    for raw in cases:
        rewritten, tables = validate_and_rewrite(compile_smq(parse_smq(raw)))
        assert tables and tables[0] == raw["view"]
        assert "LIMIT 1000" in rewritten or "LIMIT " in rewritten  # guard 强制 LIMIT 兜底


def test_like_quote_stripped_then_guard_safe():
    """like 值带单引号：编译层消毒去引号 → 注入载荷降级为普通 LIKE 字面量，产物仍过 guard。"""
    from modules.nl2sql.guard import validate_and_rewrite

    sql = compile_smq(parse_smq({"view": "v_nl_lead", "filters": [
        {"column": "project_name", "op": "like", "value": "x' OR 1=1 --"}]}))
    rewritten, tables = validate_and_rewrite(sql)
    assert tables == ["v_nl_lead"]
    assert rewritten.count("'") == 2  # 仅 LIKE 字面量包裹引号——消毒后载荷内无引号，不可逃逸


def test_explain_verdict_thresholds_and_failclosed():
    """EXPLAIN 判定：行数/成本超限拒、解析失败 fail-closed 拒、正常放行。"""
    from modules.nl2sql.service import _explain_verdict

    ok_plan = [{"Plan": {"Plan Rows": 200, "Total Cost": 300.5}}]
    ok, reason, summary = _explain_verdict(ok_plan)
    assert ok and summary["est_rows"] == 200.0 and summary["total_cost"] == 300.5
    ok, reason, _ = _explain_verdict([{"Plan": {"Plan Rows": 5_000_000, "Total Cost": 1.0}}])
    assert not ok and "行" in reason
    ok, reason, _ = _explain_verdict([{"Plan": {"Plan Rows": 10, "Total Cost": 999_999.0}}])
    assert not ok and "代价" in reason
    ok, reason, _ = _explain_verdict([{"no_plan_key": 1}])
    assert not ok and "不可解析" in reason  # fail-closed
    ok, reason, _ = _explain_verdict("not-a-json")
    assert not ok
