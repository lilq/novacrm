"""B-R07 语义层单测：口径冲突检测 / maker-checker（updater≠creator）/ AI 只读面收敛。"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

import time

from infra.db import tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.semantic.models import SemanticMetric  # noqa: E402
from modules.semantic.service import detect_conflicts, get_published, upsert_metric  # noqa: E402

T = int(f"92{str(int(time.time() * 1000))[-7:]}")  # 每次运行独立租户（防跨运行残留）


async def _mk(session, **kw) -> None:
    kw.setdefault("creator_id", 1)
    kw.setdefault("creator_name", "a")
    session.add(SemanticMetric(id=new_id(), tenant_id=T, status=1, **kw))
    await session.commit()


async def test_conflict_prevented_by_unique_index(db_ready):
    """口径冲突的**预防层**：唯一部分索引禁止同 (view, column) 两条 published——第二人录第二条
    生效口径 → IntegrityError（口径打架在写入面被拒，〔K12〕口径唯一性）。"""
    import sqlalchemy as sa

    async with tenant_session(T) as s:
        await _mk(s, view_name="v_nl_x", column_name="amount", name="金额口径A", description="A")
        with pytest.raises(sa.exc.DBAPIError):
            s.add(SemanticMetric(id=new_id(), tenant_id=T, view_name="v_nl_x", column_name="amount",
                                 name="金额口径B", description="B", status=1, creator_id=2, creator_name="b"))
            await s.commit()
        await s.rollback()
        # 防御检测层：无重复时返回空（历史/豁免窗口冲突由 detect_conflicts 兜底——
        # 唯一索引建于迁移,重复行只可能存在于索引建立之前,检测函数即为此而设）
        conflicts = await detect_conflicts(s, T)
        assert all(c["column"] != "amount" for c in conflicts)


async def test_maker_checker_on_published_update(db_ready):
    """maker-checker：改他人创建的 published 行 → pending_second_review（不等同生效）。"""
    async with tenant_session(T) as s:
        await _mk(s, view_name="v_nl_y", column_name="money", name="合同金额", description="d",
                  creator_id=111, creator_name="创建人")
        out = await upsert_metric(s, T, (222, "另一管理员"), {
            "view_name": "v_nl_y", "column_name": "money", "name": "合同金额改",
            "description": "改口径", "formula_sql": "money", "unit": "元"})
        assert out["status"] == "pending_second_review", "改他人口径必须走第二人确认"
        row = await get_published(s, T, "v_nl_y", "money")
        assert row.creator_id == 111, "生效行 creator 不变（pending 不改归属）"


async def test_ai_readonly_surface(db_ready):
    """AI 只读面：get_published 可读；写入面仅 upsert_metric（admin REST 调用）——
    工具注册表不提供语义层写工具（结构性收敛，此处断言注册表无 semantic 写工具）。"""
    from ai.tools.registry import get_registry

    reg = get_registry()
    for s in reg.list_specs():
        assert not s["id"].startswith("semantic."), "语义层不得工具化写入口（AI 只读，〔K12〕）"
