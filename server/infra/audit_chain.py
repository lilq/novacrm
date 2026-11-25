"""审计哈希链（B-G02，AI_SECURITY §8.1）：append-only 审计的防篡改取证。

口径：
- 按日分段：seq 当日单调递增；row_hash = sha256(prev_hash ‖ canonical(row payload))——
  任何历史行被篡改/删除，其后续行全部验证失败（链式暴露）
- prev_hash 取「当日链上最后一行」（并发写入以 INSERT 串行化为准——单 writer 事务顺序；
  并发场景由日锚点校验兜底暴露乱序）
- 日锚点：每日封段把「昨日最后 row_hash」写独立存储（锚点目录 + 备份目录异地副本；
  KMS 包裹随 §6A-1 I8）——锚点在外，改库内历史无法伪造配套锚点
- 举证包：某租户某日审计行 + 逐行重算 + 锚点对照，一键导出
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .log import get_logger

log = get_logger("audit.chain")

ANCHOR_DIR = Path(__file__).resolve().parent.parent / "var" / "audit_anchors"


def canonical(payload: dict) -> str:
    """行载荷的规范化序列化（键排序、去 None 差异——哈希输入的稳定形态）。"""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))


def row_hash(prev_hash: str | None, payload: dict) -> str:
    return hashlib.sha256(((prev_hash or "") + canonical(payload)).encode("utf-8")).hexdigest()


async def audit_write(session: AsyncSession, tenant_id: int, *, category: str, action: str,
                      actor_type: int = 1, actor_id: int | None = None,
                      actor_name: str | None = None, target_type: str | None = None,
                      target_id: str | None = None, before: dict | None = None,
                      after: dict | None = None) -> None:
    """哈希链审计统一写入（新代码入口；存量 service 的散点 add 逐批迁移——登记）。

    prev/seq 取「当日链上最后一行」；行哈希覆盖全部业务列（canonical 后 sha256）。
    """
    from .snowflake import new_id

    # 日界用 **DB 会话时区** 的 now() 直接比较（ADR-041 B.7 同族教训：Python UTC 日期与
    # DB to_char 的 CST 日期在 00:00–08:00 CST 窗口内错开一日 → 链找不到前行而断裂）
    last = (await session.execute(text(
        "SELECT seq, row_hash FROM sys_audit_log "
        "WHERE row_hash IS NOT NULL "
        "AND to_char(gmt_create_time, 'YYYY-MM-DD') = to_char(now(), 'YYYY-MM-DD') "
        "ORDER BY seq DESC LIMIT 1"))).first()
    seq = (int(last.seq) + 1) if last else 1
    prev = last.row_hash if last else None
    payload = {"id": None, "tenant_id": tenant_id, "category": category, "actor_type": actor_type,
               "actor_id": actor_id, "actor_name": actor_name, "action": action,
               "target_type": target_type, "target_id": target_id,
               "before": before or {}, "after": after or {}, "seq": seq}
    rid = new_id()
    payload["id"] = rid
    rh = row_hash(prev, payload)
    await session.execute(text(
        "INSERT INTO sys_audit_log (id, tenant_id, category, actor_type, actor_id, actor_name, action, "
        "target_type, target_id, before, after, gmt_create_time, prev_hash, row_hash, seq) "
        "VALUES (:id, :t, :c, :at, :aid, :an, :act, :tt, :tid, CAST(:bf AS jsonb), CAST(:af AS jsonb), "
        "now(), :ph, :rh, :sq)"),
        {"id": rid, "t": tenant_id, "c": category, "at": actor_type, "aid": actor_id, "an": actor_name,
         "act": action, "tt": target_type, "tid": target_id, "bf": canonical(before or {}),
         "af": canonical(after or {}), "ph": prev, "rh": rh, "sq": seq})


async def verify_day(session: AsyncSession, tenant_id: int, day: str) -> dict:
    """逐行重算某租户某日的哈希链（举证核心；返回断链位置——篡改可检测）。"""
    rows = (await session.execute(text(
        "SELECT id, seq, prev_hash, row_hash, category, actor_type, actor_id, actor_name, action, "
        "target_type, target_id, before, after, gmt_create_time "
        "FROM sys_audit_log WHERE tenant_id = :t AND row_hash IS NOT NULL "
        "AND to_char(gmt_create_time, 'YYYY-MM-DD') = :d ORDER BY seq"),
        {"t": tenant_id, "d": day})).all()
    expect_prev = None
    for r in rows:
        payload = {"id": r.id, "tenant_id": tenant_id, "category": r.category,
                   "actor_type": r.actor_type, "actor_id": r.actor_id, "actor_name": r.actor_name,
                   "action": r.action, "target_type": r.target_type, "target_id": r.target_id,
                   "before": r.before or {}, "after": r.after or {}, "seq": r.seq}
        rh = row_hash(expect_prev, payload)
        if rh != r.row_hash:
            return {"ok": False, "broken_at_seq": r.seq, "id": str(r.id),
                    "reason": "row_hash 不匹配（行内容被篡改或乱序）"}
        if r.prev_hash != expect_prev:
            return {"ok": False, "broken_at_seq": r.seq, "id": str(r.id),
                    "reason": "prev_hash 断链（有行被删除或插入）"}
        expect_prev = r.row_hash
    return {"ok": True, "rows": len(rows), "final_hash": expect_prev}


async def seal_yesterday(session: AsyncSession | None = None) -> dict:
    """日锚点封段（scheduler 每日 00:05）：昨日最后 row_hash 写独立存储（锚点目录）。
    查询跨租户——无 session 时自建 owner 通道（与配额对账同口径）。"""
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    if session is None:
        from .config import get_settings
        from sqlalchemy.ext.asyncio import create_async_engine

        mig = get_settings().migration_url or get_settings().database_url
        eng = create_async_engine(mig, connect_args={"connect_timeout": 5})
        own = await eng.connect()
    else:
        own = session
    try:
        last = (await own.execute(text(
            "SELECT tenant_id, row_hash FROM sys_audit_log WHERE row_hash IS NOT NULL "
            "AND to_char(gmt_create_time, 'YYYY-MM-DD') = :d ORDER BY gmt_create_time DESC LIMIT 1"),
            {"d": yesterday})).first()
    finally:
        if session is None:
            await own.close()
            await eng.dispose()
    ANCHOR_DIR.mkdir(parents=True, exist_ok=True)
    anchor = {"day": yesterday, "final_hash": last.row_hash if last else None,
              "tenant": int(last.tenant_id) if last else None,
              "sealed_at": datetime.now(timezone.utc).isoformat()}
    (ANCHOR_DIR / f"anchor_{yesterday}.json").write_text(
        json.dumps(anchor, ensure_ascii=False), encoding="utf-8")
    return anchor


def load_anchor(day: str) -> dict | None:
    p = ANCHOR_DIR / f"anchor_{day}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
