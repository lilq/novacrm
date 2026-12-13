"""CC19 托管配置 db 集成：签名快照/版本/回滚 + maker-checker + 审计（marker=db）。"""
from __future__ import annotations

import time

import pytest
from sqlalchemy import text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from infra.db import get_session_factory, tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.identity.models import SysFeatureFlag, SysTenant  # noqa: E402
from modules.identity.service import PrincipalContext  # noqa: E402

SCOPE = "ai_flags"


def _suffix() -> str:
    return str(int(time.time() * 1000))[-9:]


async def _mk_tenant(name: str) -> int:
    factory = get_session_factory()
    async with factory() as session:
        t = SysTenant(id=new_id(), name=name, type=1, status=1)
        session.add(t)
        await session.commit()
        return int(t.id)


async def _rm(tid: int, max_version: int) -> None:
    import sqlalchemy.ext.asyncio as _sae

    from infra.config import get_settings

    owner_url = get_settings().database_url.replace("novacrm_app:", "novacrm_owner:", 1)
    engine = _sae.create_async_engine(owner_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text(
                "DELETE FROM ai_managed_config WHERE scope = :s AND version > :v"),
                {"s": SCOPE, "v": max_version})
            await conn.execute(text("DELETE FROM sys_audit_log WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM sys_tenant WHERE id = :t"), {"t": tid})
    finally:
        await engine.dispose()


async def _max_version(tid: int) -> int:
    async with tenant_session(tid) as s:
        return int((await s.execute(text(
            "SELECT coalesce(max(version), 0) FROM ai_managed_config WHERE scope = :s"),
            {"s": SCOPE})).scalar() or 0)


async def test_managed_config_publish_and_maker_checker_rollback(db_ready, monkeypatch):
    from api.routes.ai_ops_config import (RollbackBody, ScopeBody, managed_config,
                                          publish_config, rollback_config)

    monkeypatch.setenv("NOVA_MANAGED_CONFIG_KEY", "test-managed-config-key")
    tid = await _mk_tenant(f"mcfg{_suffix()}")
    baseline = await _max_version(tid)
    try:
        # CC19：托管配置按 ff_managed_config 门控（默认 off）——本用例验证开启后的完整链路
        async with tenant_session(tid) as s:
            s.add(SysFeatureFlag(id=new_id(), tenant_id=tid,
                                 flag_key="ff_managed_config", enabled=True))
            await s.commit()
        admin = PrincipalContext(user_id=10, sid="s-test", tenant_id=tid, membership_id=12,
                                 permissions={"*": ["*"]}, data_scope=3,
                                 roles=["tenant_admin"], caller_tokens=[], realname="admin")
        v1_payload = {"flags": {"ff_tools": True}, "note": "v1"}
        v2_payload = {"flags": {"ff_tools": False}, "note": "v2"}
        async with tenant_session(tid) as s:
            first = await publish_config(SCOPE, ScopeBody(payload=v1_payload), s, admin, None)
            second = await publish_config(SCOPE, ScopeBody(payload=v2_payload), s, admin, None)
        assert first["data"]["version"] + 1 == second["data"]["version"]

        # 回滚需第二确认人：自批 → 422
        async with tenant_session(tid) as s:
            with pytest.raises(Exception) as exc:
                await rollback_config(SCOPE, RollbackBody(version=first["data"]["version"],
                                                          approved_by=admin.user_id), s, admin, None)
        assert "CHECKER_REQUIRED" in str(exc.value)

        async with tenant_session(tid) as s:
            out = await rollback_config(SCOPE, RollbackBody(version=first["data"]["version"],
                                                            approved_by=99), s, admin, None)
        assert out["data"]["active"] is True
        async with tenant_session(tid) as s:
            active = await managed_config(SCOPE, s, admin)
        assert active["data"]["active"]["payload"] == v1_payload  # 回滚后与 v1 一致
        async with tenant_session(tid) as s:
            actions = (await s.execute(text(
                "SELECT action FROM sys_audit_log WHERE tenant_id = :t "
                "AND action IN ('config.publish', 'config.rollback')"), {"t": tid})).scalars().all()
        assert "config.publish" in actions and "config.rollback" in actions
    finally:
        await _rm(tid, baseline)
