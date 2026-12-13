"""EV 方案 flag 生效端到端验证（API 级；TestClient + dependency_overrides）。

验证目标：4 个 feature flag 开启后，机制在**真实 HTTP 路由链路**上生效（不是函数级演练）：
- `ff_stepup_grant` on：accept 缺码 → 423 STEPUP.REQUIRED；challenge 签发成功；off → 403/正常路径
- `ff_eval_paired_replay` on：candidate→gray 无 paired 结论 → 400 SKILL.PAIRED_GATE
- 其余（rollout_bps/evolution）为治理后台语义，flag 生效由 verify_evolution_chain.py 演练覆盖。
flag 开关直接写 sys_feature_flag 平台行 + 清 Valkey 缓存（is_flag_on 5s 缓存），用后恢复。
"""
from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from api import deps
from api.main import app
from infra.db import get_session_factory, tenant_session
from modules.identity.service import PrincipalContext

TENANT = 406135083179896832
USER = 406135083188285440
MEMBER = 406135083351863296


def _principal() -> PrincipalContext:
    return PrincipalContext(user_id=USER, sid="t", tenant_id=TENANT,
                            membership_id=MEMBER, is_group=False)


async def _override_session():
    async with tenant_session(TENANT) as session:
        yield session


async def _set_platform_flag(flag_key: str, value: str) -> None:
    """平台行开关：**owner 通道**（平台行 RLS 对 app 角色不可见，UPDATE 会静默 0 行——
    与迁移同通道，deploy compose 的 NOVA_MIGRATION_URL 同角色）。value = on/off/shadow。"""
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(
        "postgresql+psycopg://novacrm_owner:novacrm_dev_pw@127.0.0.1:5432/novacrm")
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SET row_security = off"))  # owner 需显式关（FORCE RLS）
            await conn.execute(text(
                "UPDATE sys_feature_flag SET enabled = :on, value = :v, updated_at = now() "
                "WHERE flag_key = :k AND tenant_id IS NULL"),
                {"on": value != "off", "v": json_str(value), "k": flag_key})
    finally:
        await engine.dispose()
    # 清 is_flag_on 的 5s Valkey 缓存（平台 + 租户两把）
    from infra.cache import get_valkey

    v = get_valkey()
    try:
        await v.delete(f"flag:{TENANT}:{flag_key}")
        await v.delete(f"flag:None:{flag_key}")
    except Exception:  # noqa: S110
        pass


def json_str(v: str) -> str:
    import json

    return json.dumps(v)


@pytest.fixture(scope="module")
def client():
    app.dependency_overrides[deps.require_principal] = _principal
    app.dependency_overrides[deps.provide_session] = _override_session
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture(scope="module")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="module")
def _db():
    """模块级 DB 通道（迁移 flag 行 / 插演练 plan）。"""
    return None


def _run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro) \
        if False else asyncio.run(coro)


# ── ff_stepup_grant：API 级 423 链路 ──────────────────────────────────────

def _insert_plan(tenant_id: int, plan_id: int) -> None:
    async def _go():
        from infra.snowflake import new_id

        async with tenant_session(tenant_id, **{"app.system_job": "1"}) as s:
            await s.execute(text(
                "INSERT INTO ai_plan (id, tenant_id, agent_id, op, status, diff, reason, "
                "skill_version, expires_at, gmt_create_time) VALUES "
                "(:i, :t, 'a1_lead', 'tool_call', 'pending', "
                "'{\"tool_call\": {\"tool_id\": \"crm.task.create\", \"args\": {}}}'::jsonb, "
                "'EV 验证演练', 'v1', now() + interval '24 hours', now()) "
                "ON CONFLICT (id) DO NOTHING"),
                {"i": plan_id, "t": tenant_id})
            await s.commit()
    _run(_go())


def _delete_plan(tenant_id: int, plan_id: int) -> None:
    async def _go():
        async with tenant_session(tenant_id, **{"app.system_job": "1"}) as s:
            await s.execute(text("DELETE FROM ai_plan WHERE id=:i AND tenant_id=:t"),
                            {"i": plan_id, "t": tenant_id})
            await s.commit()
    _run(_go())


def _reset_stepup_grants(tenant_id: int) -> None:
    async def _go():
        async with tenant_session(tenant_id) as s:
            await s.execute(text("DELETE FROM ai_stepup_grant WHERE tenant_id=:t"), {"t": tenant_id})
            await s.commit()
    _run(_go())


def test_stepup_flag_off_challenge_forbidden(client):
    """flag off：challenge 路由直接 403（现行为）。"""
    _run(_set_platform_flag("ff_stepup_grant", "off"))
    r = client.post(f"/api/v1/ai/gov/plans/1/authorize-challenge")
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "STEPUP.DISABLED"


def test_stepup_flag_on_accept_without_code_locked(client):
    """flag on：accept 缺 stepup_code → 423 STEPUP.REQUIRED（双端契约：shared STEPUP_TRIGGER_CODES）。"""
    _run(_set_platform_flag("ff_stepup_grant", "on"))
    _insert_plan(TENANT, 406500000000009001)
    try:
        r = client.post("/api/v1/ai/gov/plans/406500000000009001/accept", json={"note": None})
        assert r.status_code == 423, r.text
        assert r.json()["detail"]["code"] == "STEPUP.REQUIRED"
    finally:
        _delete_plan(TENANT, 406500000000009001)


def test_stepup_flag_on_challenge_issues_bound_code(client):
    """flag on：challenge 200 签发一次性码（绑定 plan 逐笔），consume 后 accept 不再 423（码检查通过）。"""
    _run(_set_platform_flag("ff_stepup_grant", "on"))
    _reset_stepup_grants(TENANT)
    _insert_plan(TENANT, 406500000000009002)
    try:
        r = client.post("/api/v1/ai/gov/plans/406500000000009002/authorize-challenge")
        assert r.status_code == 200, r.text
        body = r.json()["data"]
        assert body["code"] and body["target"] == "plan:406500000000009002"
        # 码错误 → 423 CODE_MISMATCH（不重签发、防枚举）
        r2 = client.post("/api/v1/ai/gov/plans/406500000000009002/accept",
                         json={"note": None, "stepup_code": "WRONGCOD"})
        assert r2.status_code == 423 and r2.json()["detail"]["code"] == "STEPUP.CODE_MISMATCH"
        # 正确码 → 通过 stepup 闸（后续 PlanError/GATE2 等业务判定，不再 423）
        r3 = client.post("/api/v1/ai/gov/plans/406500000000009002/accept",
                         json={"note": None, "stepup_code": body["code"]})
        assert r3.status_code != 423, r3.text  # 码闸已过；后续失败属业务判定（plan 治理链路）
        # 同码重放 → 423（一次性消费）
        r4 = client.post("/api/v1/ai/gov/plans/406500000000009002/accept",
                         json={"note": None, "stepup_code": body["code"]})
        assert r4.status_code == 423 and r4.json()["detail"]["code"] == "STEPUP.NO_GRANT"
    finally:
        _reset_stepup_grants(TENANT)
        _delete_plan(TENANT, 406500000000009002)


# ── ff_eval_paired_replay：发布门 API 级 ──────────────────────────────────

def test_paired_flag_on_blocks_gray_without_gate_record(client):
    """flag on：candidate→gray 无 paired 结论 → 400 SKILL.PAIRED_GATE（EV2+EV1 链）。"""
    async def _setup():
        async with tenant_session(0, **{"app.system_job": "1"}) as s:
            # memory.extract v2 重置 candidate（演练遗留 active）
            await s.execute(text(
                "UPDATE ai_skill SET status='candidate', gray_tenants='{}' "
                "WHERE skill_id='memory.extract' AND version='v2'"))
            await s.commit()

    async def _teardown():
        async with tenant_session(0, **{"app.system_job": "1"}) as s:
            await s.execute(text(
                "UPDATE ai_skill SET status='active', published_at=now() "
                "WHERE skill_id='memory.extract' AND version='v2'"))
            await s.commit()

    _run(_setup())
    _run(_set_platform_flag("ff_eval_paired_replay", "on"))
    try:
        # 平台管理员身份才可发布——临时改 settings 白名单（测试后恢复）
        from infra.config import get_settings

        settings = get_settings()
        old_admin_ids = settings.platform_admin_ids
        settings.platform_admin_ids = str(USER)
        r = client.post("/api/v1/ai/skills/registry/memory.extract/versions/v2/status",
                        json={"status": "gray", "gray_tenants": [TENANT], "reason": "flag 验证"})
        settings.platform_admin_ids = old_admin_ids
        # 状态码随 _err 映射（SkillRegistryError → 422），关键是门禁结论 code
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["code"] == "SKILL.PAIRED_GATE"
    finally:
        app.dependency_overrides[deps.require_principal] = _principal
        _run(_set_platform_flag("ff_eval_paired_replay", "off"))
        _run(_teardown())
