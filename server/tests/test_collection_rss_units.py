"""P1-2 RSS 采集通道单测：URL 校验 / DTD 剥离 / RSS2.0+Atom 解析 / HTML 清洗 / 抓取容错。"""
from __future__ import annotations

import httpx
import pytest

from modules.collection import rss
from modules.collection.rss import (
    DEFAULT_FEED_LIMIT,
    RssError,
    _strip_decl,
    _strip_html,
    fetch_feed,
    parse_feed,
    validate_feed_url,
)

pytestmark = [pytest.mark.asyncio]

RSS20 = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<title>AI Weekly</title>
<item><title>Agent 框架 &lt;em&gt;盘点&lt;/em&gt;</title>
  <link>https://example.com/a/1</link>
  <description>&lt;script&gt;evil()&lt;/script&gt;&lt;p&gt;本期盘点主流 &lt;b&gt;Agent&lt;/b&gt; 框架。</description>
  <pubDate>Mon, 07 Dec 2026 08:00:00 GMT</pubDate></item>
<item><title>无正文条目</title><link>https://example.com/a/2</link></item>
</channel></rss>"""

ATOM = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<title>Research Feed</title>
<entry><title>Paper: Agentic RAG</title>
  <link rel="alternate" href="https://arxiv.org/abs/2601.00001"/>
  <summary>我们提出 agentic 检索框架。</summary>
  <updated>2026-12-08T00:00:00Z</updated></entry>
</feed>"""


# ── URL 校验 ──────────────────────────────────────────────────────────────────────────

def test_validate_feed_url_accepts_http_https():
    assert validate_feed_url("https://example.com/feed.xml") == "https://example.com/feed.xml"
    assert validate_feed_url("http://blog.internal:8080/rss") == "http://blog.internal:8080/rss"


@pytest.mark.parametrize("url", [
    "file:///etc/passwd",
    "ftp://example.com/rss",
    "javascript:alert(1)",
    "https://",  # 无主机名
])
def test_validate_feed_url_rejects_bad_scheme_or_host(url):
    with pytest.raises(RssError):
        validate_feed_url(url)


def test_validate_feed_url_rejects_embedded_credentials():
    """URL 内嵌用户名/密码 → 拒（凭证可能落日志/审计）。"""
    with pytest.raises(RssError):
        validate_feed_url("https://user:secret@example.com/feed.xml")


def test_validate_feed_url_rejects_overlong():
    with pytest.raises(RssError):
        validate_feed_url("https://example.com/" + "a" * 600)


# ── DTD 剥离（XXE/实体扩展防御纵深）────────────────────────────────────────────────────

def test_strip_decl_removes_doctype_with_internal_subset():
    xml = '<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><rss/>'
    out = _strip_decl(xml)
    assert "DOCTYPE" not in out and "ENTITY" not in out
    assert "<rss/>" in out


def test_strip_decl_removes_stylesheet_pi():
    out = _strip_decl('<?xml version="1.0"?><?xml-stylesheet href="x.css"?><rss/>')
    assert "xml-stylesheet" not in out


def test_parse_feed_rejects_undefined_entity_after_decl_strip():
    """DOCTYPE 被剥离后，实体引用不再展开而是解析失败（fail-closed，而非回读本地文件）。"""
    evil = '<!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]><rss><channel><item>' \
           '<title>&x;</title></item></channel></rss>'
    with pytest.raises(RssError):
        parse_feed(evil)


# ── 解析 ──────────────────────────────────────────────────────────────────────────────

def test_parse_feed_rss20_with_html_stripped():
    items = parse_feed(RSS20)
    assert len(items) == 2
    first = items[0]
    assert first["title"] == "Agent 框架 盘点"  # 实体还原 + 标签去除
    assert "evil()" not in first["content"] and "<p>" not in first["content"]
    assert "Agent 框架" in first["content"]
    assert first["source_url"] == "https://example.com/a/1"
    assert first["published"].startswith("Mon, 07 Dec 2026")


def test_parse_feed_atom():
    items = parse_feed(ATOM)
    assert len(items) == 1
    assert items[0]["title"] == "Paper: Agentic RAG"
    assert items[0]["source_url"] == "https://arxiv.org/abs/2601.00001"
    assert "agentic 检索框架" in items[0]["content"]


def test_parse_feed_limit_and_titleless_dropped():
    xml = "<rss><channel>" + "".join(
        f"<item><title>t{i}</title></item>" for i in range(30)) + "</channel></rss>"
    assert len(parse_feed(xml, limit=5)) == 5
    assert len(parse_feed(xml)) == DEFAULT_FEED_LIMIT
    assert len(parse_feed("<rss><channel><item><link>x</link></item></channel></rss>")) == 0


def test_parse_feed_rejects_unknown_root():
    with pytest.raises(RssError):
        parse_feed("<html><body>x</body></html>")


def test_strip_html_collapses_whitespace():
    assert _strip_html("<p>a</p>\n  <b> b </b>") == "a b"


# ── 抓取（MockTransport；trust_env=False 由实现保证）──────────────────────────────────

def _patch_http(monkeypatch, handler):
    real_client = httpx.AsyncClient  # 保存原引用——factory 内不能经被替换的模块属性递归

    def _factory(**kwargs):
        kwargs.pop("trust_env", None)  # 实现必须显式传 trust_env=False——这里只注入 mock 载体
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(rss.httpx, "AsyncClient", _factory)


async def test_fetch_feed_parses_response(monkeypatch):
    _patch_http(monkeypatch, lambda req: httpx.Response(200, text=RSS20))
    items = await fetch_feed("https://example.com/feed.xml")
    assert len(items) == 2


async def test_fetch_feed_http_error_wrapped(monkeypatch):
    _patch_http(monkeypatch, lambda req: httpx.Response(500, text="boom"))
    with pytest.raises(RssError, match="RSS 抓取失败"):
        await fetch_feed("https://example.com/feed.xml")


async def test_fetch_feed_oversize_rejected(monkeypatch):
    _patch_http(monkeypatch, lambda req: httpx.Response(200, text="x" * (rss.MAX_FEED_BYTES + 1)))
    with pytest.raises(RssError, match="超限"):
        await fetch_feed("https://example.com/feed.xml")


async def test_fetch_feed_validates_url_before_network(monkeypatch):
    """非法 URL 在出网前即拒（不出网）。"""
    called = {"n": 0}

    def handler(req):
        called["n"] += 1
        return httpx.Response(200, text=RSS20)

    _patch_http(monkeypatch, handler)
    with pytest.raises(RssError):
        await fetch_feed("file:///etc/passwd")
    assert called["n"] == 0
