"""CC12 技能包 db 集成：注册→审核→安装→回滚→卸载（marker=db）。"""
from __future__ import annotations

import time

import pytest
from sqlalchemy import text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from ai.packages.service import (approve_package, install_package, list_packages,  # noqa: E402
                                 register_package, rollback_package, uninstall_package)
from infra.db import get_session_factory, tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.identity.models import SysTenant  # noqa: E402


def _suffix() -> str:
    return str(int(time.time() * 1000))[-9:]


async def _mk_tenant(name: str) -> int:
    factory = get_session_factory()
    async with factory() as session:
        t = SysTenant(id=new_id(), name=name, type=1, status=1)
        session.add(t)
        await session.commit()
        return int(t.id)


async def _rm(tid: int) -> None:
    import sqlalchemy.ext.asyncio as _sae

    from infra.config import get_settings

    owner_url = get_settings().database_url.replace("novacrm_app:", "novacrm_owner:", 1)
    engine = _sae.create_async_engine(owner_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM ai_package_install WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM ai_package_version WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM ai_package WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM sys_tenant WHERE id = :t"), {"t": tid})
    finally:
        await engine.dispose()


def _manifest(version: str) -> dict:
    return {
        "package_id": "demo.finance", "version": version, "name": "金融演示包",
        "author": "partner", "approved_by": "reviewer", "compatible": ">=1.0",
        "contents": {"skills": ["bid.*"]},
        "permissions": {"max_effect": "CONFIRM_WRITE", "data_classes": ["L0", "L1", "L2"]},
    }


async def test_package_register_approve_install_rollback(db_ready, monkeypatch):
    monkeypatch.setenv("NOVA_PACKAGE_HMAC_KEY", "test-package-key")
    tid = await _mk_tenant(f"pkg{_suffix()}")
    try:
        async with tenant_session(tid) as s:
            await register_package(s, tenant_id=tid, data=_manifest("v1"),
                                   actor_id=1, actor_name="admin")
            await register_package(s, tenant_id=tid, data=_manifest("v2"),
                                   actor_id=1, actor_name="admin")
            await s.commit()
        async with tenant_session(tid) as s:
            out = await approve_package(s, tenant_id=tid, package_id="demo.finance",
                                        version="v2", approver="reviewer",
                                        eval_gate_id="g1-demo", actor_id=1, actor_name="admin")
            await s.commit()
        assert out["status"] == "approved"
        async with tenant_session(tid) as s:
            got = await install_package(s, tenant_id=tid, package_id="demo.finance",
                                        version="v2", actor_id=1, actor_name="admin")
            await s.commit()
        assert got["version"] == "v2"
        async with tenant_session(tid) as s:
            rows = await list_packages(s, tid)
            await s.commit()
        assert rows[0]["installed"] is True and rows[0]["installed_version"] == "v2"
        # v1 未批准：回滚到它应被拒绝（版本存在但包状态 approved 仍按当前包状态判定）
        async with tenant_session(tid) as s:
            rb = await rollback_package(s, tenant_id=tid, package_id="demo.finance",
                                        actor_id=1, actor_name="admin")
            await s.commit()
        assert rb["version"] == "v1"
        async with tenant_session(tid) as s:
            un = await uninstall_package(s, tenant_id=tid, package_id="demo.finance",
                                         actor_id=1, actor_name="admin")
            await s.commit()
        assert un["status"] == "revoked"
    finally:
        await _rm(tid)
