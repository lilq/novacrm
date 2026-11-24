"""I7 集团域确定性单测：SLA 工作日 / 查重归一 / 数据权限边界 / 路由登记（不依赖 DB）。"""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from modules.group import service as group
from modules.perf import service as perf
from modules.identity.service import PrincipalContext


def _p(roles, managed=()):
    return PrincipalContext(user_id=1, sid="", tenant_id=9, membership_id=5, group_roles=list(roles),
                            is_group=True, managed_tenant_ids=list(managed))


def test_sla_two_working_days_and_urgent_one():
    """仲裁 SLA（PRD〔R23〕）：默认 2 个工作日；紧急（距截止 ≤5 天）缩为 1 个工作日；跳过周末。"""
    thu = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)  # 周四
    assert group.sla_due(thu, False) == datetime(2026, 11, 30, 10, 0, tzinfo=UTC)  # 周四 → 下周一
    assert group.sla_due(thu, True) == datetime(2026, 11, 27, 10, 0, tzinfo=UTC)   # 周四 → 周五
    assert group.sla_due(datetime(2026, 11, 27, 9, 0, tzinfo=UTC), True).weekday() == 0  # 周五 → 下周一


def test_normalize_matches_sql_regex():
    """查重归一与 fn_group_dedup 的 SQL 正则同口径：去空白/标点、忽略大小写。"""
    assert group.normalize_project("XX市 会展中心-幕墙工程（二期）") == "xx市会展中心幕墙工程二期"
    assert group.normalize_project("  A/B 《C》 ") == "abc"
    assert group.normalize_project(None) == ""


def test_data_permission_separation():
    """配置权与数据权分离（〔R8〕）+ 管辖范围默认空（〔R10〕）。"""
    assert group.data_tenants(_p(["group_admin"])) == []            # 账户管理员：无数据权限
    assert group.data_tenants(_p(["group_manager"], [3, 1])) == [1, 3]
    assert group.data_tenants(_p(["group_approver"], [2])) == [2]
    assert group.data_tenants(_p(["group_manager"])) == []           # 未授管辖 = 无管辖
    plain = PrincipalContext(user_id=1, sid="", tenant_id=1, membership_id=1)
    assert group.data_tenants(plain) == []                            # 非集团上下文


def test_kb_tokens_strip_group_principal():
    """知识库检索不展开 p:g（KB〔K22〕/PRD〔R47〕）：集团身份不自动解锁子公司知识。"""
    p = PrincipalContext(user_id=1, sid="", tenant_id=1, membership_id=1,
                         caller_tokens=["p:t:1", "p:m:1", "p:g:1", "p:x"])
    from modules.identity.service import kb_tokens
    assert kb_tokens(p) == ["p:t:1", "p:m:1", "p:x"]


def test_group_routes_registered():
    from api.routes import group as routes
    paths = {r.path for r in routes.router.routes}
    for must in ("/group/open", "/group/join", "/group/mine", "/collisions/check", "/collisions/requests",
                 "/group/overview", "/group/browse/{kind}", "/group/subsidiaries", "/group/invites",
                 "/group/members", "/group/members/{membership_id}/role", "/group/members/{membership_id}/scope",
                 "/group/collisions", "/group/collisions/{request_id}/decide", "/group/audit"):
        assert must in paths, must


def test_cross_ttenant_functions_reject_unknown_without_leaking_sql():
    """函数抛出的非预期异常统一包装为 GROUP.FN_FAILED，不把 SQL 文本回给调用方。"""
    err = group._fn_error(RuntimeError('relation "x" does not exist\nCONTEXT: PL/pgSQL'))
    assert err.code == "GROUP.FN_FAILED" and "relation" not in str(err)
    assert group._fn_error(RuntimeError("COLLISION.NOT_ARBITER\nCONTEXT: x")).code == "COLLISION.NOT_ARBITER"


def test_group_manager_can_manage_targets_in_group_context():
    """集团账户上下文：集团管理人员的绩效管理权来自集团角色，而不是业务租户的数据范围。"""
    mgr = _p(["group_manager"])                       # 集团租户内 data_scope 仍为默认（本人）
    assert mgr.data_scope == 1 and group.data_tenants(mgr) == []  # 无管辖 = 无数据权限（不变）
    assert perf.can_manage(mgr) is True
    assert perf.can_manage(_p(["group_admin"])) is False          # 账户管理员：配置权 ≠ 绩效管理权
    plain = PrincipalContext(user_id=1, sid="", tenant_id=1, membership_id=1, data_scope=1)
    assert perf.can_manage(plain) is False
    assert perf.can_manage(PrincipalContext(user_id=1, sid="", tenant_id=1, membership_id=1, data_scope=2)) is True
