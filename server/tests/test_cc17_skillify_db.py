"""CC17 技能自创建 db 集成：成功 run → 草案落库（intent=create / source_kind=trace）。"""
from __future__ import annotations

import time

import pytest
from sqlalchemy import select, text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from ai.evolution.drafts import AiSkillDraft  # noqa: E402
from ai.ledger import AgentRun  # noqa: E402
from infra.db import get_session_factory, tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.identity.models import SysFeatureFlag, SysTenant  # noqa: E402
from modules.identity.service import PrincipalContext  # noqa: E402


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
            await conn.execute(text("DELETE FROM ai_skill_draft WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM agent_runs WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM sys_feature_flag WHERE tenant_id = :t"), {"t": tid})
            await conn.execute(text("DELETE FROM sys_tenant WHERE id = :t"), {"t": tid})
    finally:
        await engine.dispose()


async def test_mine_persists_create_draft(db_ready):
    from api.routes.ai_skillify import MineBody, mine_skill

    tid = await _mk_tenant(f"skillify{_suffix()}")
    run_id = new_id()
    try:
        async with tenant_session(tid) as s:
            s.add(SysFeatureFlag(id=new_id(), tenant_id=tid, flag_key="ff_skillify", enabled=True))
            s.add(AgentRun(id=run_id, tenant_id=tid, agent_id="a3_project", skill="task.execute",
                           status=1, trigger="chat", queue_class="interactive", turns=2,
                           creator_id=9, creator_name="tester",
                           context={"goal": "检查客户并生成跟进建议"},
                           tool_calls=[{"tool": "crm.customer.read", "ok": True},
                                       {"tool": "crm.activity.create", "ok": True}]))
            await s.commit()
        principal = PrincipalContext(user_id=9, sid="s-test", tenant_id=tid, membership_id=11,
                                     permissions={"*": ["*"]}, data_scope=1,
                                     caller_tokens=[], realname="tester")
        async with tenant_session(tid) as s:
            out = await mine_skill(MineBody(run_id=int(run_id), domain="crm"), s, principal)
        data = out["data"]
        assert data["draft_id"] > 0 and data["golden_cases"] >= 3
        async with tenant_session(tid) as s:
            draft = (await s.execute(select(AiSkillDraft).where(
                AiSkillDraft.id == data["draft_id"]))).scalars().one()
        assert draft.intent == "create" and draft.source_kind == "trace"
        assert draft.trace_run_id == int(run_id) and draft.status == "draft"
        assert int(run_id) in (draft.source_refs or {}).get("run_ids", [])
        assert draft.proposed_body_md.startswith("---\n")
        assert f"skill_id: {data['skill_id']}" in draft.proposed_body_md
        # 治理字段由平台模板生成；正文只含步骤/检查清单/反例/用例
        assert "## 步骤" in draft.proposed_body_md
        assert "## 评测用例" in draft.proposed_body_md

        # 审核链：列表 → 批准 → 导出 PR 工件（服务不写 Git）
        admin = PrincipalContext(user_id=10, sid="s-admin", tenant_id=tid, membership_id=12,
                                 permissions={"*": ["*"]}, data_scope=3,
                                 roles=["tenant_admin"], caller_tokens=[], realname="admin")
        from api.routes.ai_skillify import ReviewBody, export_draft, list_drafts, review

        async with tenant_session(tid) as s:
            listed = await list_drafts(None, 20, s, admin)
        assert any(x["draft_id"] == str(data["draft_id"]) for x in listed["data"]["drafts"])
        async with tenant_session(tid) as s:
            reviewed = await review(int(data["draft_id"]), ReviewBody(decision="approve",
                                                                     note="质量门通过"), s, admin)
        assert reviewed["data"]["status"] == "approved"
        async with tenant_session(tid) as s:
            payload = await export_draft(int(data["draft_id"]), s, admin)
        assert payload["data"]["files"][0]["path"].endswith("/SKILL.md")
        assert payload["data"]["review_evidence"]["approved_by"] == "admin"
    finally:
        await _rm(tid)
