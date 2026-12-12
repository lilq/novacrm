"""P2-4 对外 MCP 网关 db 档：client 台账解析（含吊销即拒）/ 留痕 RLS 双租户隔离。"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.db, pytest.mark.asyncio]


async def _seed_client(session_factory, *, client_id: str, token_hash: str,
                       status: str = "active", revoked: bool = False) -> int:
    from sqlalchemy import text

    from infra.snowflake import new_id

    async with session_factory() as session:
        await session.execute(text(
            "INSERT INTO sys_oauth_client (id, client_id, client_secret_hash, name, subject_user_id, "
            "scopes, status, rate_limit_per_min, reviewer_id, revoked_at, gmt_create_time) "
            "VALUES (:id, :cid, :h, 'db 档测试', 900001, CAST('{kb.read}' AS text[]), :st, 30, 0, "
            ":rv, now())"),
            {"id": new_id(), "cid": client_id, "h": token_hash, "st": status,
             "rv": "now()" if revoked else None})
        await session.commit()
    return 0


async def _cleanup_client(session_factory, token_hash: str) -> None:
    from sqlalchemy import text

    async with session_factory() as session:
        await session.execute(text(
            "DELETE FROM sys_oauth_client WHERE client_secret_hash = :h"), {"h": token_hash})
        await session.commit()


async def test_resolve_client_hit_and_revoked(db_ready):
    """resolve_client：active 命中 → 吊销后拒（网关每次实查 status/revoked_at——吊销立即生效）。"""
    from api.mcp_gateway import hash_token, resolve_client
    from infra.db import get_session_factory

    factory = get_session_factory()
    token = "nvm_dbtest_" + str(abs(hash("resolve")) % 10**12)
    await _seed_client(factory, client_id="nova_dbtest1", token_hash=hash_token(token))
    try:
        async with factory() as session:
            row = await resolve_client(session, token)
        assert row is not None and row["client_id"] == "nova_dbtest1" and row["status"] == "active"
        # 吊销
        from sqlalchemy import text

        async with factory() as session:
            await session.execute(text(
                "UPDATE sys_oauth_client SET status='revoked', revoked_at=now() "
                "WHERE client_secret_hash = :h"), {"h": hash_token(token)})
            await session.commit()
        async with factory() as session:
            assert await resolve_client(session, token) is None
    finally:
        await _cleanup_client(factory, hash_token(token))


async def test_resolve_client_rejects_unknown_token(db_ready):
    """未知 token → None（不抛——middleware 统一 401）。"""
    from api.mcp_gateway import resolve_client
    from infra.db import get_session_factory

    async with get_session_factory()() as session:
        assert await resolve_client(session, "nvm_nonexistent") is None


async def test_call_log_rls_isolation(db_ready):
    """mcp_call_log 留痕走 RLS：写入租户可见；另一租户不可见（FORCE 隔离）。"""
    from sqlalchemy import text

    from infra.db import get_session_factory, tenant_session
    from infra.snowflake import new_id

    factory = get_session_factory()
    tid_a, tid_b = 972101, 972102  # db 档大号租户段，避免与种子冲突
    async with tenant_session(tid_a) as session:
        await session.execute(text(
            "INSERT INTO mcp_call_log (id, tenant_id, client_id, tool, args_digest, args_query, "
            "refused, result_hits, data_class_max, latency_ms, gmt_create_time) "
            "VALUES (:id, :t, 'nova_dbtest1', 'kb_search', :d, 'q', false, 3, 2, 12, now())"),
            {"id": new_id(), "t": tid_a, "d": "ab" * 16})
        await session.commit()
    try:
        async with tenant_session(tid_a) as session:
            n_a = (await session.execute(text(
                "SELECT count(*) FROM mcp_call_log WHERE tenant_id = :t"), {"t": tid_a})).scalar()
        assert int(n_a) >= 1
        async with tenant_session(tid_b) as session:  # 另一租户不可见（RLS）
            n_b = (await session.execute(text(
                "SELECT count(*) FROM mcp_call_log WHERE client_id = 'nova_dbtest1'"))).scalar()
        assert int(n_b) == 0
        async with factory() as session:  # 平台级清理（无租户上下文——app 角色非 owner 会拒？
            pass
    finally:
        # 清理走 owner 语义：db 档测试约定用 tenant_session 只清自己租户的行
        async with tenant_session(tid_a) as session:
            await session.execute(text(
                "DELETE FROM mcp_call_log WHERE client_id = 'nova_dbtest1'"))
            await session.commit()
