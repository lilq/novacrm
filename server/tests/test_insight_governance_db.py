"""AI_INSIGHT_GOVERNANCE DB 集成用例（需活 PostgreSQL，marker=db）。

覆盖：报告制品 → 复核批次 → 部分批准 → 批准 → 发布幂等 → 跨租户 RLS 不可见。
数据自管理：临时租户 + finally 清理（与 test_credentials_db 同款）。
"""
from __future__ import annotations

import os
import time
from datetime import UTC, date, datetime, timedelta

import pytest
import sqlalchemy.ext.asyncio as sae
from sqlalchemy import text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from infra.db import get_session_factory, tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.identity.models import SysTenant  # noqa: E402
from modules.report import publish as publish_service  # noqa: E402
from modules.report import service as report_service  # noqa: E402
from modules.report.facts import sha256_json  # noqa: E402
from modules.review import service as review_service  # noqa: E402


async def _mk_tenant(name: str) -> int:
    async with get_session_factory()() as session:
        row = SysTenant(id=new_id(), name=name, type=1, status=1)
        session.add(row)
        await session.commit()
        return int(row.id)


def _owner_engine():
    from infra.config import get_settings

    app_url = os.environ.get("NOVA_DATABASE_URL") or get_settings().database_url
    owner_url = app_url.replace("novacrm_app:", "novacrm_owner:", 1)
    return sae.create_async_engine(owner_url)


async def _cleanup(tenant_id: int, report_id: int | None, batch_id: int | None,
                   bundle_id: int | None) -> None:
    engine = _owner_engine()
    try:
        async with engine.begin() as conn:
            if report_id:
                await conn.execute(text("DELETE FROM ai_report_publish_attempt WHERE tenant_id=:t AND report_id=:r"),
                                   {"t": tenant_id, "r": report_id})
                await conn.execute(text("DELETE FROM ai_report_revision WHERE tenant_id=:t AND report_id=:r"),
                                   {"t": tenant_id, "r": report_id})
                await conn.execute(text("DELETE FROM ai_report WHERE tenant_id=:t AND id=:r"),
                                   {"t": tenant_id, "r": report_id})
            if batch_id:
                await conn.execute(text("DELETE FROM ai_review_item WHERE tenant_id=:t AND batch_id=:b"),
                                   {"t": tenant_id, "b": batch_id})
                await conn.execute(text("DELETE FROM ai_review_batch WHERE tenant_id=:t AND id=:b"),
                                   {"t": tenant_id, "b": batch_id})
            if bundle_id:
                await conn.execute(text("DELETE FROM ai_fact_bundle WHERE tenant_id=:t AND id=:b"),
                                   {"t": tenant_id, "b": bundle_id})
            await conn.execute(text("DELETE FROM sys_tenant WHERE id=:t"), {"t": tenant_id})
    finally:
        await engine.dispose()


async def test_report_lifecycle_review_publish_idempotent_and_rls():
    suffix = str(int(time.time() * 1000))[-9:]
    ta = await _mk_tenant(f"洞察治理A-{suffix}")
    tb = await _mk_tenant(f"洞察治理B-{suffix}")
    actor = (0, "system-test")
    start, end = date(2099, 2, 1), date(2099, 2, 7)
    report_id = batch_id = bundle_id = None
    try:
        async with tenant_session(ta, **{"app.system_job": "1"}) as s:
            payload = {
                "factpack_version": "1.0", "kind": "weekly_report",
                "period": {"start": str(start), "end": str(end), "timezone": "Asia/Shanghai"},
                "metrics": {"leads_new": {"this": 2, "last": 1, "change": 1.0}},
                "entities": {"top_opportunities": []},
                "data_quality": {"queries_ok": True, "sources": ["crm_lead"], "row_counts": {},
                                 "missing_sources": [], "stale_sources": [], "sample_sufficient": True,
                                 "as_of": datetime.now(UTC).isoformat(), "timezone": "Asia/Shanghai",
                                 "definitions": {"leads_new": "test"}},
                "evidence_index": {"leads_new.this": 2},
            }
            bundle = await report_service.create_fact_bundle(
                s, ta, kind="weekly_report", payload=payload, payload_sha=sha256_json(payload),
                data_quality=payload["data_quality"], as_of=datetime.now(UTC),
                period_start=start, period_end=end, actor=actor)
            bundle_id = int(bundle.id)
            report = await report_service.get_or_create_report(
                s, ta, kind="weekly_report", period_start=start, period_end=end,
                title="测试周报", actor=actor)
            report_id = int(report.id)
            rev = await report_service.add_revision(
                s, ta, report, content_md="# 测试周报\n", content_json={**payload, "claims": []},
                content_sha="test-sha", fact_bundle=bundle, generated_by="rule_fallback", actor=actor)
            batch = await report_service.create_report_review_batch(s, ta, report, rev, actor=actor)
            batch_id = int(batch["batch_id"])
            items = (await review_service.list_batch(s, ta, batch_id))["items"]
            assert items
            await review_service.decide(
                s, ta, batch_id, [{"item_key": i["item_key"], "decision": "approve"} for i in items], actor)
            committed = await review_service.commit(s, ta, batch_id, item_keys=None, actor=actor)
            assert committed["pending"] == 0 and committed["committed"] == len(items)
            await report_service.approve_report(s, ta, report, actor)
            dry = await publish_service.publish_report(
                s, ta, report, rev, channels=["inbox"], dry_run=True, actor=actor)
            assert dry["attempts"][0]["status"] == "dry_run"
            sent = await publish_service.publish_report(
                s, ta, report, rev, channels=["inbox"], dry_run=False, actor=actor)
            assert sent["attempts"][0]["status"] == "sent"
            again = await publish_service.publish_report(
                s, ta, report, rev, channels=["inbox"], dry_run=False, actor=actor)
            assert again["attempts"][0]["status"] == "skipped"
            await s.commit()

        # 跨租户 RLS：B 看不到 A 的报告
        async with tenant_session(tb, **{"app.system_job": "1"}) as s2:
            assert await report_service.get_report(s2, tb, report_id) is None
            assert await report_service.list_reports(s2, tb, kind="weekly_report") == []
    finally:
        await _cleanup(ta, report_id, batch_id, bundle_id)
        await _cleanup(tb, None, None, None)


async def test_mcp_token_rotation_grace_and_expiry():
    """§4.7 token 轮换：旧 token 在 previous_expires_at 前可解析，过期即失效。"""
    from api.mcp_gateway import hash_token, resolve_client
    from modules.mcp.models import SysOauthClient

    tenant_id = await _mk_tenant(f"洞察治理MCP-{str(int(time.time() * 1000))[-9:]}")
    client_id = f"nova_rot_{str(int(time.time() * 1000))[-8:]}"
    try:
        async with tenant_session(tenant_id) as s:
            s.add(SysOauthClient(
                id=new_id(), client_id=client_id, client_secret_hash=hash_token("new-token"),
                previous_secret_hash=hash_token("old-token"),
                previous_expires_at=datetime.now(UTC) + timedelta(hours=1),
                name="rotation-test", subject_user_id=1, scopes=["kb.read"],
                status="active", rate_limit_per_min=30, reviewer_id=1,
                gmt_create_time=datetime.now(UTC),
            ))
            await s.commit()
        async with tenant_session(tenant_id) as s:
            assert await resolve_client(s, "old-token") is not None
            assert await resolve_client(s, "new-token") is not None
            await s.execute(text(
                "UPDATE sys_oauth_client SET previous_expires_at = now() - interval '1 hour' "
                "WHERE client_id = :c"), {"c": client_id})
            await s.commit()
        async with tenant_session(tenant_id) as s:
            assert await resolve_client(s, "old-token") is None
            assert await resolve_client(s, "new-token") is not None
    finally:
        engine = _owner_engine()
        try:
            async with engine.begin() as conn:
                await conn.execute(text("DELETE FROM sys_oauth_client WHERE client_id=:c"), {"c": client_id})
                await conn.execute(text("DELETE FROM sys_tenant WHERE id=:t"), {"t": tenant_id})
        finally:
            await engine.dispose()
