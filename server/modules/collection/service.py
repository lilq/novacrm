"""采集管道服务（C-R09；PRD §5.9 / BUILD_ITERATIONS I8 四表三入口 / 设计 v2.2 §5.5）。

管道：source（P68 管理，上限默认 5/行业包 10）→ fetch（抓取→解析→入池）→ item（池）
→ review（P70 复核队列，<0.8 强制进）→ 入库（competitor 空间 proposed，KB maker-checker 既有闸）。
- confidence 由代码计算：来源可信度(kind 权重) × 字段齐全度 × 去重命中惩罚——确定性〔R3〕；
  <0.8 进复核队列（单机本地档无云升级链，登记 OPS）。
- 污点降级：外部内容 taint 基线 1（消费侧 trust_class 压 Effect，TOOLS §7.5 污点规则）；
  入口注入初筛（guard.screen_item）命中 → taint=3（压 AUTO_WRITE，AI_SECURITY 污点增强）
- 抓取通道：manual（粘贴/文件文本）与 http_import（内网白名单 URL，egress 闸内）；
  rss_import（RSS 订阅源，真正出网抓取——域名须在 deploy/egress/smokescreen.acl.yaml 登记）；
  mcp 随 C-W02 试点接 mcp.call。本模块不 import ai/（摘要经组装层 LLM）。
"""
from __future__ import annotations


from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.log import get_logger
from infra.snowflake import new_id
from modules.collection.prefilter import prefilter_item, should_drop, should_review
from modules.identity.service import is_flag_value

from .guard import screen_item

log = get_logger("collection")

SOURCE_KIND_TRUST = {"mcp": 0.9, "manual": 0.8, "http_import": 0.6, "rss_import": 0.5}  # 来源可信度（代码常量）
CONF_THRESHOLD = 80  # ×100 整数；<80 进复核队列
DEFAULT_MAX_SOURCES = 5
INDUSTRY_PACK_MAX = 10
REQUIRED_FIELDS = ("title", "content")  # 字段齐全度的必需字段


class CollectionError(Exception):
    pass


async def create_source(session: AsyncSession, tenant_id: int, person: tuple[int, str],
                        data: dict) -> dict:
    """P68 采集源登记（建表上限：默认 5、行业包 10——上限=该行 max_sources 列的语义）。

    上限判定按租户现有源数 vs 已有源行的 max_sources 多数值（简化：取现有行最大 max_sources，
    无行则默认 5）。"""
    rows = (await session.execute(text(
        "SELECT count(*) AS n, COALESCE(max(max_sources), :d) AS cap FROM collection_source "
        "WHERE tenant_id = :t AND deleted_at IS NULL"),
        {"t": tenant_id, "d": DEFAULT_MAX_SOURCES})).mappings().first()
    if rows["n"] >= int(rows["cap"] or DEFAULT_MAX_SOURCES):
        raise CollectionError(f"采集源已达上限（{rows['cap']}）——行业包租户可申请提升至 {INDUSTRY_PACK_MAX}")
    kind = str(data.get("kind") or "manual")
    if kind not in SOURCE_KIND_TRUST:
        raise CollectionError(f"kind 须为 {sorted(SOURCE_KIND_TRUST)}")
    sid = new_id()
    await session.execute(text(
        "INSERT INTO collection_source (id, tenant_id, name, kind, endpoint_url, scope_key, "
        "max_sources, status, creator_id, creator_name, gmt_create_time) "
        "VALUES (:id, :t, :n, :k, :u, :sk, :ms, 1, :c, :cn, now())"),
        {"id": sid, "t": tenant_id, "n": str(data.get("name") or "")[:120], "k": kind,
         "u": str(data.get("endpoint_url") or "")[:500], "sk": str(data.get("scope_key") or "competitor")[:60],
         "ms": int(data.get("max_sources") or DEFAULT_MAX_SOURCES), "c": person[0], "cn": person[1]})
    return {"id": str(sid), "name": data.get("name"), "kind": kind}


async def begin_fetch(session: AsyncSession, tenant_id: int, source_id: int, trigger: str) -> int:
    log_id = new_id()
    await session.execute(text(
        "INSERT INTO collection_fetch_log (id, tenant_id, source_id, trigger, status, started_at) "
        "VALUES (:id, :t, :s, :tg, 'running', now())"),
        {"id": log_id, "t": tenant_id, "s": source_id, "tg": trigger[:30]})
    return log_id


async def finish_fetch(session: AsyncSession, tenant_id: int, log_id: int, *, ok: bool,
                       items_new: int = 0, items_review: int = 0, error: str | None = None) -> None:
    await session.execute(text(
        "UPDATE collection_fetch_log SET status = :st, items_new = :n, items_review = :r, "
        "error = :e, finished_at = now() WHERE id = :id AND tenant_id = :t"),
        {"id": log_id, "t": tenant_id, "st": "ok" if ok else "failed", "n": items_new,
         "r": items_review, "e": (error or "")[:1000] or None})


def compute_confidence(source_kind: str, item: dict, duplicate: bool) -> int:
    """confidence 由代码计算（确定性）：来源可信度 × 字段齐全度 × 去重惩罚。"""
    trust = SOURCE_KIND_TRUST.get(source_kind, 0.5)
    filled = sum(1 for f in REQUIRED_FIELDS if str(item.get(f) or "").strip())
    completeness = filled / len(REQUIRED_FIELDS)
    title_len_bonus = min(len(str(item.get("title") or "")) / 40.0, 1.0) * 0.1
    conf = trust * (0.7 * completeness + 0.3 * min(1.0, completeness + title_len_bonus))
    if duplicate:
        conf *= 0.5  # 疑似重复：置信对折（进复核队列）
    return int(round(conf * 100))


async def ingest_items(session: AsyncSession, tenant_id: int, person: tuple[int, str],
                       source_id: int, log_id: int, items: list[dict]) -> dict:
    """入池：同源同题幂等；confidence 代码计算；<80 进复核队列（review 表）；
    注入初筛命中 → taint=3 + 结构化日志（injection_flagged 计数随返回值可观察）。"""
    kind_row = (await session.execute(text(
        "SELECT kind FROM collection_source WHERE id = :s AND tenant_id = :t AND deleted_at IS NULL"),
        {"s": source_id, "t": tenant_id})).mappings().first()
    if kind_row is None:
        raise CollectionError("采集源不存在")
    new_n, review_n, flagged_n = 0, 0, 0
    dropped_n = 0
    prefilter_mode = await is_flag_value(tenant_id, "ff_prefilter")
    for it in items[:50]:  # 单次批量上限 50（防解析型 DoS 同口径）
        title = str(it.get("title") or "").strip()[:255]
        if not title:
            continue
        screened, inj_hits = screen_item({"title": title, "content": it.get("content")})
        taint = int(screened["taint"])
        pf = prefilter_item(title, str(it.get("content") or ""))
        if prefilter_mode == "on" and should_drop(pf):
            dropped_n += 1
            await log.awarning("collection item dropped by prefilter", tenant=tenant_id,
                               source=source_id, rule=pf.get("rule_id"), title=title[:60])
            continue
        if inj_hits:
            flagged_n += 1
            await log.awarning("collection item injection flagged", tenant=tenant_id,
                               source=source_id, hits=inj_hits, title=title[:60])
        dup = (await session.execute(text(
            "SELECT count(*) FROM collection_item WHERE tenant_id = :t AND source_id = :s "
            "AND title = :ti AND deleted_at IS NULL"), {"t": tenant_id, "s": source_id, "ti": title})).scalar()
        conf = compute_confidence(kind_row["kind"], it, duplicate=bool(dup))
        # 预筛命中 review：强制进复核队列（不丢弃；shadow 只记录不生效）
        if prefilter_mode == "on" and should_review(pf) and not dup:
            conf = min(conf, CONF_THRESHOLD - 1)
        iid = new_id()
        await session.execute(text(
            "INSERT INTO collection_item (id, tenant_id, source_id, fetch_log_id, title, content, "
            "source_url, confidence, taint, pool_status, creator_id, creator_name, gmt_create_time) "
            "VALUES (:id, :t, :s, :fl, :ti, :ct, :u, :cf, :ta, :ps, :c, :cn, now()) "
            "ON CONFLICT DO NOTHING"),
            {"id": iid, "t": tenant_id, "s": source_id, "fl": log_id, "ti": title,
             "ct": str(it.get("content") or "")[:8000], "u": str(it.get("source_url") or "")[:500],
             "cf": conf, "ta": taint, "ps": "review" if conf < CONF_THRESHOLD else "pooled",
             "c": person[0], "cn": person[1]})
        if conf < CONF_THRESHOLD:
            await session.execute(text(
                "INSERT INTO collection_review (id, tenant_id, item_id, status, creator_id, creator_name, "
                "gmt_create_time) VALUES (:id, :t, :i, 'pending', :c, :cn, now())"),
                {"id": new_id(), "t": tenant_id, "i": iid, "c": person[0], "cn": person[1]})
            review_n += 1
        else:
            new_n += 1
    return {"items_new": new_n, "items_review": review_n, "items_dropped": dropped_n,
            "injection_flagged": flagged_n, "threshold": CONF_THRESHOLD}


async def review_item(session: AsyncSession, tenant_id: int, person: tuple[int, str],
                      item_id: int, approve: bool, reason: str | None = None) -> dict:
    """P70 复核（maker-checker：采集人 ≠ 复核人由路由层校验角色；这里落状态）。"""
    st = "approved" if approve else "rejected"
    await session.execute(text(
        "UPDATE collection_review SET status = :st, reason = :r, reviewer_id = :c, reviewer_name = :cn, "
        "reviewed_at = now() WHERE item_id = :i AND tenant_id = :t AND status = 'pending'"),
        {"i": item_id, "t": tenant_id, "st": st, "r": (reason or "")[:250],
         "c": person[0], "cn": person[1]})
    await session.execute(text(
        "UPDATE collection_item SET pool_status = :ps, gmt_modify_time = now() "
        "WHERE id = :i AND tenant_id = :t"),
        {"i": item_id, "t": tenant_id, "ps": "pooled" if approve else "review"})
    return {"item_id": str(item_id), "status": st}


async def list_review_queue(session: AsyncSession, tenant_id: int, limit: int = 50) -> list[dict]:
    rows = (await session.execute(text(
        "SELECT i.id, i.title, i.confidence, i.source_url, i.taint, i.gmt_create_time, s.name AS source_name "
        "FROM collection_item i JOIN collection_source s ON s.id = i.source_id "
        "WHERE i.tenant_id = :t AND i.pool_status = 'review' AND i.deleted_at IS NULL "
        "ORDER BY i.gmt_create_time DESC LIMIT :l"),
        {"t": tenant_id, "l": limit})).mappings().all()
    return [{"id": str(r["id"]), "title": r["title"], "confidence": r["confidence"],
             "source_url": r["source_url"], "taint": r["taint"], "source_name": r["source_name"],
             "time": str(r["gmt_create_time"])} for r in rows]


async def list_fetch_logs(session: AsyncSession, tenant_id: int, limit: int = 50) -> list[dict]:
    rows = (await session.execute(text(
        "SELECT f.id, f.source_id, s.name AS source_name, f.trigger, f.status, f.items_new, "
        "f.items_review, f.error, f.started_at, f.finished_at "
        "FROM collection_fetch_log f JOIN collection_source s ON s.id = f.source_id "
        "WHERE f.tenant_id = :t AND f.deleted_at IS NULL ORDER BY f.id DESC LIMIT :l"),
        {"t": tenant_id, "l": limit})).mappings().all()
    return [{"id": str(r["id"]), "source": r["source_name"], "trigger": r["trigger"],
             "status": r["status"], "items_new": r["items_new"], "items_review": r["items_review"],
             "error": r["error"], "started_at": str(r["started_at"])} for r in rows]


__all__ = ["create_source", "begin_fetch", "finish_fetch", "ingest_items", "compute_confidence",
           "review_item", "list_review_queue", "list_fetch_logs", "CollectionError",
           "CONF_THRESHOLD", "DEFAULT_MAX_SOURCES", "INDUSTRY_PACK_MAX"]
