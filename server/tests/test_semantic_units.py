"""B-R07 语义层单测：口径冲突检测 / maker-checker（updater≠creator）/ AI 只读面收敛。"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

import time

from infra.db import tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.semantic.models import SemanticMetric  # noqa: E402
from modules.semantic.service import (  # noqa: E402
    SemanticConflict, detect_conflicts, get_published, review_metric, upsert_metric)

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
    """maker-checker：改 published 行 → pending_second_review 且变更内容落库（第二人可见）。"""
    async with tenant_session(T) as s:
        await _mk(s, view_name="v_nl_y", column_name="money", name="合同金额", description="d",
                  creator_id=111, creator_name="创建人")
        out = await upsert_metric(s, T, (222, "另一管理员"), {
            "view_name": "v_nl_y", "column_name": "money", "name": "合同金额改",
            "description": "改口径", "formula_sql": "money", "unit": "元"})
        assert out["status"] == "pending_second_review", "改已发布口径必须走第二人确认"
        row = await get_published(s, T, "v_nl_y", "money")
        assert row.creator_id == 111, "生效行 creator 不变（pending 不改归属）"
        # 2026-11-28 核查修复：变更内容必须暂存落库（此前被搁置修改不落库，第二人无从审起）
        assert row.pending_change and row.pending_change["formula_sql"] == "money"
        assert row.pending_by == 222
        # 在途变更单未处理时，第二张提交被拒（PRD §5.1 一对象一待决卡同口径）
        with pytest.raises(SemanticConflict):
            await upsert_metric(s, T, (333, "第三管理员"), {
                "view_name": "v_nl_y", "column_name": "money", "name": "x", "description": "x"})


async def test_maker_checker_creator_self_edit_pending(db_ready):
    """2026-11-28 核查修复：creator 自改自己的 published 行也必须走第二人确认（此前直接生效——
    单人租户完全无 checker 参与，方向倒置）。"""
    async with tenant_session(T) as s:
        await _mk(s, view_name="v_nl_z", column_name="cnt", name="数量", description="d",
                  creator_id=444, creator_name="自改人")
        out = await upsert_metric(s, T, (444, "自改人"), {
            "view_name": "v_nl_z", "column_name": "cnt", "name": "数量",
            "description": "自改", "formula_sql": "cnt", "unit": "个"})
        assert out["status"] == "pending_second_review", "本人修改 published 行不得直接生效"
        row = await get_published(s, T, "v_nl_z", "cnt")
        assert row.formula_sql == "d" or row.description == "d", "确认前原口径不动"


async def test_review_metric_approve_and_reject(db_ready):
    """checker 步：approve 生效（第二人确认才落正式列）；reject 清暂存原口径不动；自提自审被拒。"""
    async with tenant_session(T) as s:
        await _mk(s, view_name="v_nl_r", column_name="amt", name="原口径", description="原描述",
                  formula_sql="amount", creator_id=111, creator_name="maker")
        row0 = await get_published(s, T, "v_nl_r", "amt")
        await upsert_metric(s, T, (111, "maker"), {
            "view_name": "v_nl_r", "column_name": "amt", "name": "新口径",
            "description": "新描述", "formula_sql": "amount*1.1", "unit": "元"})
        # 自提自审：提交人本人确认 → 拒（SemanticConflict）
        with pytest.raises(SemanticConflict):
            await review_metric(s, T, (111, "maker"), row0.id, "approve")
        # reject：第二人驳回 → 暂存清空、原口径不动
        out = await review_metric(s, T, (222, "checker"), row0.id, "reject")
        assert out["status"] == "rejected"
        row1 = await get_published(s, T, "v_nl_r", "amt")
        assert row1.formula_sql == "amount" and row1.pending_change is None
        # approve：重新提交 → 第二人确认 → 生效
        await upsert_metric(s, T, (111, "maker"), {
            "view_name": "v_nl_r", "column_name": "amt", "name": "新口径2",
            "description": "新描述2", "formula_sql": "amount*1.2", "unit": "元"})
        out2 = await review_metric(s, T, (222, "checker"), row1.id, "approve")
        assert out2["status"] == "published"
        row2 = await get_published(s, T, "v_nl_r", "amt")
        assert row2.formula_sql == "amount*1.2" and row2.pending_change is None


async def test_ai_readonly_surface(db_ready):
    """AI 只读面：get_published 可读；写入面仅 upsert_metric（admin REST 调用）——
    工具注册表不提供语义层写工具（结构性收敛，此处断言注册表无 semantic 写工具）。"""
    from ai.tools.registry import get_registry

    reg = get_registry()
    for s in reg.list_specs():
        assert not s["id"].startswith("semantic."), "语义层不得工具化写入口（AI 只读，〔K12〕）"
