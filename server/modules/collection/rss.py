"""RSS 订阅采集通道（P1-2；collection 第三抓取通道 rss_import——第一个真正出网通道）。

职责分层（对齐既有架构口径）：
- 本模块 = 解析 + 抓取 + 编排（确定性代码，不 import ai/——摘要仍由 intel.scan 消费面 LLM 承担）
- 解析 = 标准库 xml.etree（RSS 2.0 + Atom；不引入 feedparser——依赖登记最小化，TECH §1.2）：
  解析前剥离 DOCTYPE/stylesheet 声明（XXE/实体扩展防御纵深；expat 自带 billion-laughs 防护）
- 出网 = httpx trust_env=False（mcp_client.py:125 同款约定：出站管控由 Smokescreen 网络层强制，
  代码不旁路；**新源域名须在 deploy/egress/smokescreen.acl.yaml 登记**——GATE-3 发布事件）
- 编排 = 三段短事务（读源+开日志 → 事务外出网 → 入池+收日志），不长期占用连接池；
  落池复用 service.ingest_items（同源同题幂等 / confidence / 注入初筛 / maker-checker 全部继承）
- 定时 = scheduler/rss_jobs.py 每日 08:30（错峰 intel_scan 08:00）；手动 = POST /ai/collection/fetch-rss
"""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET

import httpx
from sqlalchemy import text

from infra.log import get_logger
from . import service as col

log = get_logger("collection.rss")

FETCH_TIMEOUT_S = 15.0
MAX_FEED_BYTES = 2_000_000   # 响应体上限（2MB，防超大响应）
DEFAULT_FEED_LIMIT = 20      # 单源单次最多入池条数（ingest_items 另有 50 硬上限）


class RssError(Exception):
    """RSS 抓取/解析失败（调用方落 fetch_log.error，不中断其他源）。"""


# ── URL 校验（应用层纵深；网络层闸 = Smokescreen ACL，见模块 docstring）──────────────

def validate_feed_url(url: str) -> str:
    """RSS 源 URL 校验：scheme 白名单 + 主机名必填 + 禁内嵌凭据（SSRF/凭证泄漏纵深）。"""
    from urllib.parse import urlparse

    u = urlparse((url or "").strip())
    if u.scheme not in ("http", "https"):
        raise RssError("RSS 源仅支持 http/https")
    if not u.hostname:
        raise RssError("RSS 源 URL 缺少主机名")
    if u.username or u.password:
        raise RssError("RSS 源 URL 不允许内嵌凭据")
    if len(url) > 500:
        raise RssError("RSS 源 URL 过长（列宽 500）")
    return url.strip()


# ── 清洗 ──────────────────────────────────────────────────────────────────────────────

_DOCTYPE_RE = re.compile(r"<!DOCTYPE.*?(?:\[.*?\])?\s*>", re.IGNORECASE | re.DOTALL)
_STYLESHEET_RE = re.compile(r"<\?xml-stylesheet[^>]*\?>", re.IGNORECASE)
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _strip_decl(xml_text: str) -> str:
    """剥离 DOCTYPE（含内部实体子集）与 stylesheet 处理指令（实体注入防御纵深）。"""
    t = _STYLESHEET_RE.sub("", xml_text or "")
    return _DOCTYPE_RE.sub("", t)


def _strip_html(raw: str | None) -> str:
    """RSS 描述常见内嵌 HTML → 纯文本（script/style 整块移除 + 去标签 + 实体还原 + 空白折叠）。"""
    t = _SCRIPT_STYLE_RE.sub(" ", raw or "")
    t = _HTML_TAG_RE.sub(" ", t)
    t = html.unescape(t)
    return _WS_RE.sub(" ", t).strip()


def _local(tag: str) -> str:
    """命名空间无关的标签局部名（RSS 2.0 / Atom / content:encoded 通吃；小写归一——pubDate）。"""
    return tag.rpartition("}")[2].lower()


# ── 解析 ──────────────────────────────────────────────────────────────────────────────

def parse_feed(xml_text: str, *, limit: int = DEFAULT_FEED_LIMIT) -> list[dict]:
    """解析 RSS 2.0 / Atom → ingest_items 条目结构 [{title, content, source_url, published}]。"""
    try:
        root = ET.fromstring(_strip_decl(xml_text))
    except ET.ParseError as exc:
        raise RssError(f"RSS XML 解析失败: {exc}") from exc

    entries: list[dict] = []
    root_name = _local(root.tag)
    if root_name == "rss":  # RSS 2.0（含 RDF 简写时 item 也挂在树内，iter 通吃）
        for el in root.iter():
            if _local(el.tag) != "item":
                continue
            d: dict = {}
            for child in el:
                name = _local(child.tag)
                if name == "title":
                    d["title"] = child.text or ""
                elif name == "link":
                    d.setdefault("source_url", (child.text or "").strip())
                elif name in ("description", "encoded"):  # description / content:encoded
                    if not d.get("content"):
                        d["content"] = child.text or ""
                elif name in ("pubdate", "date", "published", "updated"):
                    d.setdefault("published", (child.text or "").strip())
            entries.append(d)
    elif root_name == "feed":  # Atom
        for el in root:
            if _local(el.tag) != "entry":
                continue
            d = {}
            for child in el:
                name = _local(child.tag)
                if name == "title":
                    d["title"] = child.text or ""
                elif name == "link":
                    rel = child.attrib.get("rel") or "alternate"
                    href = (child.attrib.get("href") or "").strip()
                    if href and (rel == "alternate" or not d.get("source_url")):
                        d["source_url"] = href
                elif name in ("summary", "content"):
                    if not d.get("content"):
                        d["content"] = child.text or ""
                elif name in ("published", "updated"):
                    d.setdefault("published", (child.text or "").strip())
            entries.append(d)
    else:
        raise RssError(f"不支持的 feed 根元素: {root_name}")

    out: list[dict] = []
    for d in entries[:limit]:
        title = _strip_html(d.get("title"))[:200]
        if not title:
            continue  # 无标题条目丢弃（ingest_items 也有同口径兜底）
        out.append({"title": title,
                    "content": _strip_html(d.get("content"))[:2000],
                    "source_url": (d.get("source_url") or "")[:500],
                    "published": d.get("published") or ""})
    return out


# ── 抓取（事务外出网；trust_env=False 见模块 docstring）───────────────────────────────

async def fetch_feed(url: str, *, timeout_s: float = FETCH_TIMEOUT_S,
                     limit: int = DEFAULT_FEED_LIMIT) -> list[dict]:
    """拉取并解析 RSS 源；HTTP 非 2xx / 超限 / 解析失败 → RssError。"""
    url = validate_feed_url(url)
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=timeout_s,
                                     follow_redirects=True) as client:
            resp = await client.get(url, headers={
                "User-Agent": "NovaCRM-Collection/1.0 (rss_import channel)",
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
            })
            resp.raise_for_status()
            if len(resp.content) > MAX_FEED_BYTES:
                raise RssError(f"RSS 响应超限（>{MAX_FEED_BYTES} bytes）")
            body = resp.content.decode("utf-8", errors="replace")
    except httpx.HTTPError as exc:
        raise RssError(f"RSS 抓取失败: {exc}") from exc
    return parse_feed(body, limit=limit)


# ── 编排（三段短事务；供 fetch-rss 路由与 scheduler/rss_jobs 共用）────────────────────

async def fetch_source_rss(tenant_id: int, source_id: int, *, person: tuple[int, str],
                           trigger: str = "rss_auto") -> dict:
    """单源拉取编排：读源校验 → 开抓取日志 → **事务外**出网 → 入池（继承幂等/初筛/复核）→ 收日志。

    dispatch_event("collection.fetch.completed") 由调用方负责（modules 不反向依赖 api）。
    """
    from infra.db import tenant_session

    gucs = {"app.system_job": "1"} if person == (0, "system") else {}
    async with tenant_session(tenant_id, **gucs) as session:
        row = (await session.execute(text(
            "SELECT id, kind, endpoint_url, status FROM collection_source "
            "WHERE id = :s AND tenant_id = :t AND deleted_at IS NULL"),
            {"s": source_id, "t": tenant_id})).mappings().first()
        if row is None:
            raise RssError("采集源不存在")
        if row["kind"] != "rss_import":
            raise RssError(f"采集源通道为 {row['kind']}——本编排仅处理 rss_import")
        if int(row["status"] or 0) != 1:
            raise RssError("采集源已停用")
        url = str(row["endpoint_url"] or "").strip()
        if not url:
            raise RssError("采集源未配置 endpoint_url")
        url = validate_feed_url(url)
        log_id = await col.begin_fetch(session, tenant_id, source_id, trigger)
        await session.commit()

    try:
        items = await fetch_feed(url)
    except RssError as exc:
        async with tenant_session(tenant_id, **gucs) as session:
            await col.finish_fetch(session, tenant_id, log_id, ok=False, error=str(exc))
            await session.commit()
        return {"ok": False, "fetch_log_id": str(log_id), "error": str(exc)[:200],
                "items_new": 0, "items_review": 0, "injection_flagged": 0, "feed_items": 0}

    async with tenant_session(tenant_id, **gucs) as session:
        out = await col.ingest_items(session, tenant_id, person, source_id, log_id, items)
        await col.finish_fetch(session, tenant_id, log_id, ok=True,
                               items_new=out["items_new"], items_review=out["items_review"])
        await session.commit()
    await log.ainfo("rss source fetched", tenant=tenant_id, source=source_id,
                    feed_items=len(items), items_new=out["items_new"],
                    injection_flagged=out["injection_flagged"])
    return {"ok": True, "fetch_log_id": str(log_id), "feed_items": len(items), **out}


__all__ = ["RssError", "validate_feed_url", "parse_feed", "fetch_feed", "fetch_source_rss",
           "FETCH_TIMEOUT_S", "MAX_FEED_BYTES", "DEFAULT_FEED_LIMIT"]
