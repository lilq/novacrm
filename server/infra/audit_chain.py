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
import hmac
import json
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from .log import get_logger

log = get_logger("audit.chain")

ANCHOR_DIR = Path(__file__).resolve().parent.parent / "var" / "audit_anchors"


def _anchor_key() -> bytes:
    """锚点签名密钥（与审计写入密钥域分离；生产应改为独立 KMS key）。"""
    from .config import get_settings

    s = get_settings()
    raw = s.audit_anchor_key or s.field_encryption_key or s.jwt_secret
    return hashlib.sha256(f"nova-audit-anchor:{raw}".encode()).digest()


def _sign_anchor(anchor: dict) -> str:
    body = json.dumps({k: v for k, v in anchor.items() if k != "signature"},
                      ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hmac.new(_anchor_key(), body.encode(), hashlib.sha256).hexdigest()


def verify_anchor(anchor: dict) -> bool:
    sig = anchor.get("signature")
    return bool(sig) and hmac.compare_digest(sig, _sign_anchor(anchor))


def canonical(payload: dict) -> str:
    """行载荷的规范化序列化（键排序、去 None 差异——哈希输入的稳定形态）。"""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))


def row_hash(prev_hash: str | None, payload: dict) -> str:
    return hashlib.sha256(((prev_hash or "") + canonical(payload)).encode("utf-8")).hexdigest()


# ── 链头读取（tool_call_log 等裸 SQL 写入表共用）────────────────────────────
# 表名不能来自请求/配置：只允许登记过的审计表，避免拼接注入。
_CHAIN_TABLES = {
    "tool_call_log": "created_at",
}


async def chain_header(session: AsyncSession, table: str, tenant_id: int) -> tuple[int, str | None]:
    """读取指定审计表「当日最后一行」的 (seq, row_hash)，并在事务内串行化。

    与 audit_write 同一口径：`to_char(now())` 取 DB 会话时区日界；advisory lock 按租户，
    防止并发写分叉（两事务读到同一 prev 会生成两条链头）。
    """
    ts_col = _CHAIN_TABLES.get(table)
    if ts_col is None:
        raise ValueError(f"未登记的审计链表 {table!r}")
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k)::bigint)"),
                          {"k": f"nova:audit:chain:{int(tenant_id)}"})
    last = (await session.execute(text(
        f"SELECT seq, row_hash FROM {table} WHERE tenant_id = :t AND row_hash IS NOT NULL "
        f"AND to_char({ts_col}, 'YYYY-MM-DD') = to_char(now(), 'YYYY-MM-DD') "
        f"ORDER BY seq DESC LIMIT 1"), {"t": int(tenant_id)})).first()
    return (int(last.seq) + 1 if last else 1), (last.row_hash if last else None)


# ── ORM 写入自动补链（sys_audit_log 的所有散点 session.add）─────────────────
# 设计〔T85〕/§8.1 要求「每行含 prev_hash 与 row_hash」。此前只有 audit_write 一个入口
# 入链，业务模块的散点 add（report/memory/kb/bid/...）全部是裸行——链只覆盖 ai_plan 类目，
# 「篡改可检测」在业务侧不成立。这里在 flush 前统一补齐，调用方无需改签名。
_LISTENER_INSTALLED = False


def _last_chain_row(conn, dialect: str, tenant_id: int | None, ts: datetime):
    """读取某租户某日最后一行；PG 用 DB 时区日界，其他方言（单测 SQLite）用日期区间。"""
    if dialect == "postgresql":
        return conn.execute(text(
            "SELECT seq, row_hash FROM sys_audit_log WHERE row_hash IS NOT NULL "
            "AND tenant_id IS NOT DISTINCT FROM :t "
            "AND to_char(gmt_create_time, 'YYYY-MM-DD') = to_char(:ts, 'YYYY-MM-DD') "
            "ORDER BY seq DESC LIMIT 1"), {"t": tenant_id, "ts": ts}).first()
    start = datetime.combine(ts.date(), time.min, tzinfo=ts.tzinfo)
    end = start + timedelta(days=1)
    return conn.execute(text(
        "SELECT seq, row_hash FROM sys_audit_log WHERE row_hash IS NOT NULL "
        "AND tenant_id IS :t AND gmt_create_time >= :start AND gmt_create_time < :end "
        "ORDER BY seq DESC LIMIT 1"),
        {"t": tenant_id, "start": start, "end": end}).first()


def _fill_pending_chain(session: Session) -> None:
    rows = [obj for obj in session.new
            if getattr(obj, "__tablename__", "") == "sys_audit_log"
            and getattr(obj, "row_hash", None) is None]
    if not rows:
        return
    conn = session.connection()
    dialect = conn.dialect.name
    cache: dict[tuple[int | None, str], tuple[int, str | None]] = {}
    for row in rows:
        ts = getattr(row, "gmt_create_time", None) or datetime.now(timezone.utc)
        if getattr(row, "gmt_create_time", None) is None:
            row.gmt_create_time = ts
        tid = getattr(row, "tenant_id", None)
        day = ts.date().isoformat()
        key = (tid, day)
        if key in cache:
            seq, prev = cache[key]
            seq += 1
        else:
            if dialect == "postgresql":
                # 与 audit_write 相同的租户级串行化，避免并发替换链头
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k)::bigint)"),
                             {"k": f"nova:audit:chain:{int(tid or 0)}"})
            last = _last_chain_row(conn, dialect, tid, ts)
            seq, prev = (int(last.seq) + 1, last.row_hash) if last else (1, None)
        payload = {
            "id": row.id, "tenant_id": tid, "category": row.category,
            "actor_type": row.actor_type if row.actor_type is not None else 1,
            "actor_id": row.actor_id, "actor_name": row.actor_name, "action": row.action,
            "target_type": row.target_type, "target_id": row.target_id,
            "before": row.before or {}, "after": row.after or {}, "seq": seq,
        }
        rh = row_hash(prev, payload)
        row.seq, row.prev_hash, row.row_hash = seq, prev, rh
        cache[key] = (seq, rh)


def install_session_listener() -> None:
    """在 Session flush 前自动补链（幂等；由 infra.db 在 Base 定义后安装）。"""
    global _LISTENER_INSTALLED
    if _LISTENER_INSTALLED:
        return
    event.listen(Session, "before_flush", lambda session, _ctx, _instances: _fill_pending_chain(session))
    _LISTENER_INSTALLED = True


async def audit_write(session: AsyncSession, tenant_id: int, *, category: str, action: str,
                      actor_type: int = 1, actor_id: int | None = None,
                      actor_name: str | None = None, target_type: str | None = None,
                      target_id: str | None = None, before: dict | None = None,
                      after: dict | None = None, run_id: int | None = None) -> None:
    """哈希链审计统一写入（新代码入口；存量 service 的散点 add 逐批迁移——登记）。

    prev/seq 取「当日链上最后一行」；行哈希覆盖全部业务列（canonical 后 sha256）。
    评测沙箱（AI_EVAL §7.2）：写路径落 `shadow_sys_audit_log`，生产表不出现评测 run_id。
    """
    from .snowflake import new_id

    sandbox = False
    try:
        from ai.evals.sandbox import is_sandbox

        sandbox = is_sandbox()
    except Exception:  # 观测/评测模块缺失不得阻断审计（降级为生产写）
        sandbox = False
    if sandbox:
        principal = f"u:{actor_id}" if actor_id is not None else (actor_name or "unknown")
        await session.execute(text(
            "INSERT INTO shadow_sys_audit_log (id, tenant_id, run_id, eval_run_id, category, "
            "action, actor_principal, target_type, target_id, detail, gmt_create_time) "
            "VALUES (:id, :t, :r, :er, :c, :a, :p, :tt, :ti, CAST(:d AS jsonb), now())"),
            {"id": new_id(), "t": tenant_id, "r": run_id, "er": run_id, "c": category,
             "a": action, "p": principal, "tt": target_type, "ti": target_id,
             "d": json.dumps({"before": before, "after": after}, ensure_ascii=False,
                             default=str)})
        return

    # 并发串行化：prev/seq 的「读取最后一行 → 插入本行」在并发事务下会分叉（两事务读到同一
    # prev，各自生成一条链头），哈希链从「可检测篡改」退化为「随机断链」。按租户取事务级
    # advisory lock——链本身按租户独立，锁粒度与数据边界一致，避免全局锁拖慢审计写入。
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k)::bigint)"),
                          {"k": f"nova:audit:chain:{tenant_id}"})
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

    扫描 = **枚举活跃租户逐租户取昨日最后行**（novacrm_app 无 BYPASSRLS，无绑定的跨租户
    SELECT 在 FORCE RLS 下恒 0 行——此前 owner 通道实测 final_hash 恒 null、锚点从未封到值，
    「锚点在外，改库内历史无法伪造配套锚点」的举证前提失效；逐租户后取全局时间最大者）。"""
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    if session is not None:  # 测试注入：单租户直查
        last = (await session.execute(text(
            "SELECT tenant_id, row_hash FROM sys_audit_log WHERE row_hash IS NOT NULL "
            "AND to_char(gmt_create_time, 'YYYY-MM-DD') = :d ORDER BY gmt_create_time DESC LIMIT 1"),
            {"d": yesterday})).first()
        last_t, last_h = (int(last.tenant_id), last.row_hash) if last else (None, None)
    else:
        from sqlalchemy import select as _sel

        from .db import get_session_factory, tenant_session as _tenant_session
        from modules.identity.models import SysTenant as _Tenant

        async with get_session_factory()() as _s:
            tids = (await _s.execute(_sel(_Tenant.id).where(_Tenant.status != 4)
                                     .order_by(_Tenant.id))).scalars().all()
        last_t, last_h, last_ts = None, None, None
        for tid in (int(t) for t in tids):
            try:
                async with _tenant_session(tid) as own:
                    r = (await own.execute(text(
                        "SELECT tenant_id, row_hash, gmt_create_time FROM sys_audit_log "
                        "WHERE row_hash IS NOT NULL "
                        "AND to_char(gmt_create_time, 'YYYY-MM-DD') = :d "
                        "ORDER BY gmt_create_time DESC LIMIT 1"), {"d": yesterday})).first()
                if r and (last_ts is None or r.gmt_create_time > last_ts):
                    last_t, last_h, last_ts = int(r.tenant_id), r.row_hash, r.gmt_create_time
            except Exception as exc:  # 单租户失败不阻断封段（其余租户继续；缺口由 verify_day 暴露）
                log.awarning("seal_yesterday tenant scan failed", tenant=tid, error=str(exc))
    ANCHOR_DIR.mkdir(parents=True, exist_ok=True)
    anchor = {"day": yesterday, "final_hash": last_h, "tenant": last_t,
              "sealed_at": datetime.now(timezone.utc).isoformat()}
    anchor["signature"] = _sign_anchor(anchor)  # 锚点签名：改库内历史无法伪造配套锚点
    body = json.dumps(anchor, ensure_ascii=False)
    (ANCHOR_DIR / f"anchor_{yesterday}.json").write_text(body, encoding="utf-8")
    # §8.1「独立存储 + 异地」：配置镜像目录（如备份盘/NFS）后同步写第二份；
    # 只改库内历史无法同时改两份锚点，举证仍成立。
    from .config import get_settings

    mirror = (get_settings().audit_anchor_mirror_dir or "").strip()
    if mirror:
        try:
            mirror_dir = Path(mirror)
            mirror_dir.mkdir(parents=True, exist_ok=True)
            (mirror_dir / f"anchor_{yesterday}.json").write_text(body, encoding="utf-8")
        except OSError as exc:
            log.awarning("audit anchor mirror write failed", error=str(exc), dir=mirror)
    return anchor


def load_anchor(day: str) -> dict | None:
    p = ANCHOR_DIR / f"anchor_{day}.json"
    if not p.exists():
        return None
    anchor = json.loads(p.read_text(encoding="utf-8"))
    anchor["verified"] = verify_anchor(anchor)  # 举证包携带锚点验签结论
    return anchor
