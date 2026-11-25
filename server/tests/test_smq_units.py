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
