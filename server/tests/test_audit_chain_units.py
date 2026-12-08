"""B-G02 审计哈希链单测：链式写入/篡改可检测/日锚点。"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

from infra.audit_chain import audit_write, load_anchor, row_hash, seal_yesterday, verify_day  # noqa: E402

import time

T = int(f"96{str(int(time.time() * 1000))[-7:]}")  # 独立租户(防跨轮链残留)
DAY = None


async def test_chain_write_and_verify(db_ready):
    """链式写入 → verify_day 通过；**篡改一行内容 → 断链暴露**（篡改可检测验收）。"""
    import time

    from sqlalchemy import text

    from infra.db import tenant_session

    day = time.strftime("%Y-%m-%d")
    async with tenant_session(T) as s:
        await audit_write(s, T, category="TEST", action="chain.a", actor_id=1, actor_name="a",
                          target_type="t", target_id="1", after={"v": 1})
        await audit_write(s, T, category="TEST", action="chain.b", actor_id=1, actor_name="a",
                          target_type="t", target_id="1", after={"v": 2})
        await s.commit()
        ok = await verify_day(s, T, day)
        assert ok["ok"] is True and ok["rows"] >= 2
        # 篡改：直接改中间行 action。迁移 r7e2c9a4f1d8 后应用角色已无 UPDATE 权限——
        # 此时「改不动」就是 DB 层防篡改生效；未应用迁移的开发库仍应被哈希链检测出来。
        denied = False
        try:
            await s.execute(text(
                "UPDATE sys_audit_log SET action = 'chain.TAMPERED' WHERE tenant_id = :t "
                "AND action = 'chain.a'"), {"t": T})
            await s.commit()
        except Exception as exc:  # noqa: BLE001 — psycopg.errors.InsufficientPrivilege
            denied = True
            await s.rollback()
            assert "permission denied" in str(exc).lower() or "insufficientprivilege" in type(exc).__name__.lower()
        if denied:
            still_ok = await verify_day(s, T, day)
            assert still_ok["ok"] is True  # 未发生篡改，链完整
        else:
            bad = await verify_day(s, T, day)
            assert bad["ok"] is False and ("篡改" in bad["reason"] or "断链" in bad["reason"])


async def test_daily_anchor_seal(db_ready):
    """日锚点：seal_yesterday 写锚点文件 → load_anchor 读回（锚点独立于库）。"""
    anchor = await seal_yesterday()  # owner 通道自建（跨租户查询）
    assert "day" in anchor and "final_hash" in anchor
    loaded = load_anchor(anchor["day"])
    assert loaded and loaded["final_hash"] == anchor["final_hash"]


def test_row_hash_changes_with_payload():
    """行哈希对载荷敏感（同 prev 不同内容 → 不同哈希）。"""
    a = row_hash("prev", {"action": "x"})
    b = row_hash("prev", {"action": "y"})
    c = row_hash("other", {"action": "x"})
    assert a != b and a != c and b != c
