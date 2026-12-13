"""HM8 sys_credential db 集成用例（需活 PostgreSQL，marker=db）。

断言口径（AI_HARNESS_MIGRATION_DESIGN §2.6）：
  1. FORCE RLS + tenant_isolation / credential_platform_read 双策略存在
  2. $REF: 解析：租户行命中；跨租户解析 = None（fail-closed）
  3. 轮换即时生效：UPDATE 后下一次 resolve 返回新值（不缓存）
  4. 平台行（tenant_id IS NULL）对租户只读可见（SELECT 例外策略）

数据自管理：临时租户 + finally 清理（owner 通道，与 test_runlog_db 同款）。
"""
from __future__ import annotations

import os
import time

import pytest
from sqlalchemy import text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from infra.credentials import SysCredential, resolve_credential  # noqa: E402
from infra.db import bind_tenant, get_session_factory, provide_session, tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.identity.models import SysTenant  # noqa: E402


def _ts_suffix() -> str:
    return str(int(time.time() * 1000))[-9:]


async def _mk_tenant(name: str) -> int:
    factory = get_session_factory()
    async with factory() as session:
        t = SysTenant(id=new_id(), name=name, type=1, status=1)
        session.add(t)
        await session.commit()
        return int(t.id)


async def _rm_tenant(tid: int) -> None:
    import sqlalchemy.ext.asyncio as _sae

    from infra.config import get_settings

    app_url = os.environ["NOVA_DATABASE_URL"]
    owner_url = app_url.replace("novacrm_app:", "novacrm_owner:", 1)
    engine = _sae.create_async_engine(owner_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM sys_credential WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM sys_tenant WHERE id = :t"), {"t": tid})
    finally:
        await engine.dispose()


async def _insert_tenant_cred(tenant_id: int, name: str, value: str) -> int:
    async with tenant_session(tenant_id) as session:
        row = SysCredential(id=new_id(), tenant_id=tenant_id, name=name, value_secret=value)
        session.add(row)
        await session.commit()
        return int(row.id)


async def _owner_exec(sql: str, params: dict) -> None:
    import sqlalchemy.ext.asyncio as _sae

    app_url = os.environ["NOVA_DATABASE_URL"]
    owner_url = app_url.replace("novacrm_app:", "novacrm_owner:", 1)
    engine = _sae.create_async_engine(owner_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text(sql), params)
    finally:
        await engine.dispose()


async def test_sys_credential_force_rls_and_policies(db_ready):
    factory = get_session_factory()
    async with factory() as session:
        row = (await session.execute(text(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'sys_credential'"
        ))).one()
        assert row.relrowsecurity is True and row.relforcerowsecurity is True
        policies = (await session.execute(text(
            "SELECT policyname FROM pg_policies WHERE tablename = 'sys_credential'"
        ))).scalars().all()
        assert set(policies) >= {"sys_credential_tenant", "credential_platform_read"}


async def test_ref_resolve_tenant_row_and_cross_tenant_fail_closed(db_ready):
    tid_a = await _mk_tenant(f"credA{_ts_suffix()}")
    tid_b = await _mk_tenant(f"credB{_ts_suffix()}")
    try:
        name = f"wh_hmac_{_ts_suffix()}"
        await _insert_tenant_cred(tid_a, name, "secret-a")

        got = await resolve_credential(f"$REF:{name}", tid_a)
        assert got == "secret-a"

        cross = await resolve_credential(f"$REF:{name}", tid_b)
        assert cross is None  # 跨租户 fail-closed（RLS）

        missing = await resolve_credential("$REF:no_such_cred_xyz", tid_a)
        assert missing is None
    finally:
        await _rm_tenant(tid_a)
        await _rm_tenant(tid_b)


async def test_ref_rotation_takes_effect_immediately(db_ready):
    tid = await _mk_tenant(f"credR{_ts_suffix()}")
    try:
        name = f"rot_{_ts_suffix()}"
        cid = await _insert_tenant_cred(tid, name, "old-value")

        assert await resolve_credential(f"$REF:{name}", tid) == "old-value"

        factory = get_session_factory()
        async with factory() as session:
            await bind_tenant(session, tid)
            row = await session.get(SysCredential, cid)
            row.value_secret = "new-value"
            await session.commit()

        assert await resolve_credential(f"$REF:{name}", tid) == "new-value"  # 轮换即时生效
    finally:
        await _rm_tenant(tid)


async def test_platform_row_readable_by_tenant(db_ready):
    tid = await _mk_tenant(f"credP{_ts_suffix()}")
    try:
        name = f"plat_{_ts_suffix()}"
        await _owner_exec(
            "INSERT INTO sys_credential (id, tenant_id, name, value_secret) "
            "VALUES (:i, NULL, :n, :v)", {"i": new_id(), "n": name, "v": "plat-secret"})

        got = await resolve_credential(f"$REF:{name}", tid)
        assert got == "plat-secret"  # 平台行 SELECT 例外策略可见

        # 租户行覆盖平台行
        await _insert_tenant_cred(tid, name, "tenant-secret")
        assert await resolve_credential(f"$REF:{name}", tid) == "tenant-secret"
        await _owner_exec("DELETE FROM sys_credential WHERE name = :n AND tenant_id = :t",
                          {"n": name, "t": tid})
    finally:
        await _rm_tenant(tid)
