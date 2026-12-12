"""P2-5 外部渠道分发单测：渠道选择 / HMAC 签名 / 失败隔离 / 文本格式化（httpx.MockTransport）。"""
from __future__ import annotations

import hashlib
import hmac as hmac_mod
import json

import httpx
import pytest

import modules.distribution.publisher as pub
from modules.distribution.publisher import (
    FeishuPublisher,
    PublishResult,
    TelegramPublisher,
    WebhookPublisher,
    available_channels,
    push,
    weekly_digest_text,
)

pytestmark = [pytest.mark.asyncio]


def _patch_http(monkeypatch, handler):
    real_client = httpx.AsyncClient  # 保存原引用——factory 内不能经被替换的模块属性递归

    def _factory(**kwargs):
        kwargs.pop("trust_env", None)  # 实现必须显式传 trust_env=False
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(pub.httpx, "AsyncClient", _factory)


def _settings(monkeypatch, **over):
    """构造渠道配置（直接 patch get_settings——publisher 侧 lru_cache 读取）。"""
    base = {"distrib_enabled": True, "distrib_webhook_url": "", "distrib_webhook_secret": "",
            "distrib_feishu_webhook": "", "distrib_telegram_bot_token": "",
            "distrib_telegram_chat_id": ""}
    base.update(over)

    class _S:
        def __getattr__(self, name):
            return base[name]

    monkeypatch.setattr(pub, "get_settings", lambda: _S())
    return base


def test_available_channels_disabled_by_default(monkeypatch):
    """总开关关闭 → 空表（fail-open：分发是增强面，缺省零出网）。"""
    _settings(monkeypatch, distrib_enabled=False, distrib_webhook_url="https://x")
    assert available_channels() == []


def test_available_channels_per_config(monkeypatch):
    _settings(monkeypatch, distrib_webhook_url="https://wh",
              distrib_feishu_webhook="https://open.feishu.cn/hook/x")
    chans = available_channels()
    assert [c.channel_name for c in chans] == ["webhook", "feishu"]  # telegram 缺 chat_id → 不启用


async def test_webhook_send_signs_payload(monkeypatch):
    """配置 secret → 请求附 X-Nova-Signature（HMAC-SHA256），payload 含 title/text/ts。"""
    captured: dict = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["headers"] = dict(req.headers)
        captured["body"] = json.loads(req.content.decode())
        return httpx.Response(200)

    _settings(monkeypatch, distrib_webhook_url="https://wh", distrib_webhook_secret="s3cret")
    _patch_http(monkeypatch, handler)
    r = await WebhookPublisher().send("标题", "正文")
    assert r.success and r.channel == "webhook"
    sig = captured["headers"]["x-nova-signature"]
    expect = hmac_mod.new(b"s3cret",
                          json.dumps(captured["body"], ensure_ascii=False).encode(),
                          hashlib.sha256).hexdigest()
    assert sig == f"sha256={expect}"
    assert captured["body"]["title"] == "标题"


async def test_feishu_and_telegram_payloads(monkeypatch):
    """飞书 msg_type=text；Telegram sendMessage 走 bot API + chat_id。"""
    captured: dict = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured[req.url.host] = json.loads(req.content.decode())
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 42}})

    _settings(monkeypatch, distrib_feishu_webhook="https://open.feishu.cn/hook/x",
              distrib_telegram_bot_token="T1", distrib_telegram_chat_id="10086")
    _patch_http(monkeypatch, handler)
    r1 = await FeishuPublisher().send("T", "B")
    r2 = await TelegramPublisher().send("T", "B")
    assert r1.success and captured["open.feishu.cn"]["content"]["text"] == "T\nB"
    assert r2.success and r2.message_id == "42"
    assert captured["api.telegram.org"]["chat_id"] == "10086"


async def test_channel_failure_returns_result_not_raise(monkeypatch):
    """渠道 5xx → 失败结果（不抛），error 含状态码。"""

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    _settings(monkeypatch, distrib_webhook_url="https://wh")
    _patch_http(monkeypatch, handler)
    r = await WebhookPublisher().send("T", "B")
    assert r.success is False and "500" in (r.error or "")


async def test_push_isolates_channel_failures(monkeypatch):
    """多渠道并发推送：单渠道异常不影响其他渠道结果（gather + Exception 隔离）。"""

    class _Boom(pub.BasePublisher):
        channel_name = "boom"

        async def send(self, title, text):
            raise RuntimeError("net down")

    class _Ok(pub.BasePublisher):
        channel_name = "ok"

        async def send(self, title, text):
            return PublishResult("ok", True)

    results = await push("T", "B", channels=[_Boom(), _Ok()])
    by = {r.channel: r for r in results}
    assert by["boom"].success is False and "net down" in by["boom"].error
    assert by["ok"].success is True


def test_weekly_digest_text_formats_summary():
    body = weekly_digest_text({"period": "2026-12-12（近 7 天）", "calls": 89,
                               "cost": 123456,
                               "top_routes": [("chat.assistant", 45000), ("intel.scan", 30000)]})
    assert "89" in body and "123,456" in body
    assert "chat.assistant(45,000)" in body and "intel.scan(30,000)" in body
    assert "用量看板" in body


def test_publish_result_shape():
    r = PublishResult("webhook", True, message_id="m1")
    assert r.success and r.message_id == "m1" and r.error is None
