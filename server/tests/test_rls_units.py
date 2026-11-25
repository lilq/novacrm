"""RLS 双租户用例（A-07：纳入 CI 常驻；实施路线 v1.2 §3.1 / ADR-041 的机制验收）。

用例需要**活的 PostgreSQL**（marker=db）：RLS 是数据库行为，sqlite / 空桩无法证明。
断言口径与 ADR-041 A.1 一致：
  1. 租户表全部 FORCE RLS（启动断言的 pytest 形态）
  2. 跨租户读 = 0（租户 A 会话查不到租户 B 的行）
  3. 跨租户写被 WITH CHECK 拒（A 会话插 tenant_id=B 的行必须报错）
  4. 上下文缺失 fail-closed（不绑租户 → 查不到任何行）
  5. 仅事务内 SET LOCAL（commit 后 GUC 失效；连接归还后不残留）

数据自管理：每个用例建独立临时租户并写入自有行，finally 里按绑定租户清理；
清理也经 RLS 通道（绑定对应租户删），不用任何特权角色——用例自身即「应用角色的日常路径」。
"""
from __future__ import annotations

import time

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy import text

# db：需活库（make gate-full / CI gate-full 段）；asyncio：strict 模式显式标记（同既有单测惯例）
pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from infra.db import dispose_engine, get_engine, get_session_factory, tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.crm.models import CrmCustomer  # noqa: E402
from modules.identity.models import SysTenant  # noqa: E402


@pytest_asyncio.fixture()
async def db_ready():
    """用例前置：库可达。连不上让用例 ERROR（红）而非 skip——CI 里不可达本身就是故障。"""
    engine = get_engine()
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    yield engine
    await dispose_engine()


def _ts_suffix() -> str:
    return str(int(time.time() * 1000))[-9:]


async def _mk_tenant(name: str) -> int:
    """建临时租户（sys_tenant 无 tenant_id 列、不在 RLS 限定内，应用角色可写）。
    走 ORM：雪花 id 与审计六件套由应用侧默认值生成（TECH §2 通用列口径）。"""
    factory = get_session_factory()
    async with factory() as session:
        t = SysTenant(id=new_id(), name=name, type=1, status=1)
        session.add(t)
        await session.commit()
        return int(t.id)


async def _rm_tenant(tid: int) -> None:
    factory = get_session_factory()
    async with factory() as session:
        await session.execute(text("DELETE FROM sys_tenant WHERE id = :t"), {"t": tid})
        await session.commit()


async def _mk_customer(tid: int, name: str) -> int:
    """绑定租户写一条客户（合法路径），返回 id。"""
    async with tenant_session(tid) as session:
        c = CrmCustomer(id=new_id(), tenant_id=tid, customer_code=f"RLS{_ts_suffix()}",
                        customer_name=name)
        session.add(c)
        await session.commit()
        return int(c.id)


async def _rm_customers(tid: int) -> None:
    async with tenant_session(tid) as session:
        await session.execute(text("DELETE FROM crm_customer WHERE tenant_id = :t"), {"t": tid})
        await session.commit()


async def test_tenant_tables_force_rls(db_ready):
    """带 tenant_id 的表必须全部 ENABLE+FORCE（f1a7c3d9e2b4 的启动断言 pytest 形态）。"""
    async with db_ready.connect() as conn:
        counts = (await conn.execute(text(
            "SELECT count(*) AS total, "
            "count(*) FILTER (WHERE c.relrowsecurity AND c.relforcerowsecurity) AS forced "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname='public' AND c.relkind IN ('r','p') "
            "AND EXISTS (SELECT 1 FROM information_schema.columns col "
            "            WHERE col.table_schema='public' AND col.table_name=c.relname "
            "            AND col.column_name='tenant_id')"))).one()
    assert int(counts.total) > 0, "带 tenant_id 的表不存在——迁移未执行？"
    assert int(counts.total) == int(counts.forced), \
        f"FORCE RLS 不齐：{counts.forced}/{counts.total}（TECH 〔T3〕）"


async def test_cross_tenant_read_is_zero(db_ready):
    """租户 A 的会话查租户 B 的客户 = 0 行；反之亦然。"""
    ta, tb = await _mk_tenant(f"RLS读A{_ts_suffix()}"), await _mk_tenant(f"RLS读B{_ts_suffix()}")
    try:
        ca = await _mk_customer(ta, "A可见客户")
        cb = await _mk_customer(tb, "B可见客户")
        async with tenant_session(ta) as session:
            rows = (await session.execute(text(
                "SELECT id FROM crm_customer WHERE id = :c"), {"c": cb})).fetchall()
            mine = (await session.execute(text(
                "SELECT id FROM crm_customer WHERE id = :c"), {"c": ca})).fetchall()
        assert rows == [], "跨租户读泄露：A 会话读到了 B 的行"
        assert len(mine) == 1, "本租户行不可见——RLS 过严或上下文绑定失效"
    finally:
        await _rm_customers(ta)
        await _rm_customers(tb)
        await _rm_tenant(ta)
        await _rm_tenant(tb)


async def test_cross_tenant_write_rejected(db_ready):
    """A 会话插入 tenant_id=B 的行必须被 WITH CHECK 拒（RLS 是双向的）。"""
    ta, tb = await _mk_tenant(f"RLS写A{_ts_suffix()}"), await _mk_tenant(f"RLS写B{_ts_suffix()}")
    try:
        with pytest.raises(sa.exc.DBAPIError):
            async with tenant_session(ta) as session:
                await session.execute(text(
                    "INSERT INTO crm_customer (tenant_id, customer_name) VALUES (:t, :n)"),
                    {"t": tb, "n": "越权写入的行"})
                await session.commit()
        # 落库断言：B 名下确实没有这行
        async with tenant_session(tb) as session:
            n = (await session.execute(text(
                "SELECT count(*) FROM crm_customer WHERE customer_name = :n"),
                {"n": "越权写入的行"})).scalar_one()
        assert int(n) == 0, "越权写入实际落库——WITH CHECK 失效"
    finally:
        await _rm_customers(ta)
        await _rm_customers(tb)
        await _rm_tenant(ta)
        await _rm_tenant(tb)


async def test_missing_context_fail_closed(db_ready):
    """不绑定租户上下文的会话查不到任何行（NULLIF → NULL → 谓词为 NULL → 空）。"""
    ta = await _mk_tenant(f"RLS空{_ts_suffix()}")
    try:
        await _mk_customer(ta, "应有但不可见")
        factory = get_session_factory()
        async with factory() as session:  # 不 bind_tenant
            rows = (await session.execute(text("SELECT id FROM crm_customer"))).fetchall()
        assert rows == [], "缺上下文仍能读到行——fail-closed 失效"
    finally:
        await _rm_customers(ta)
        await _rm_tenant(ta)


async def test_set_local_is_transaction_scoped(db_ready):
    """SET LOCAL 只活一个事务：commit 后新事务里 GUC 已空；同连接复用不残留（连接池安全前提）。"""
    ta = await _mk_tenant(f"RLS事务{_ts_suffix()}")
    try:
        factory = get_session_factory()
        async with factory() as session:
            await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(ta)})
            in_txn = (await session.execute(text(
                "SELECT current_setting('app.tenant_id', true)"))).scalar()
            await session.commit()
            after = (await session.execute(text(
                "SELECT current_setting('app.tenant_id', true)"))).scalar()
        assert in_txn == str(ta), "事务内 GUC 未生效——上下文绑定链路断裂"
        assert after in ("", None), "SET LOCAL 残留到下一事务——违反「仅事务内」口径（T3）"
    finally:
        await _rm_customers(ta)
        await _rm_tenant(ta)
