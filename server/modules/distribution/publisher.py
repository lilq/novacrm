"""外部渠道分发（P2-5；v4 distribution 抽象的移植——站内信之外的 webhook/飞书/Telegram 外推）。

口径：
- 集成面 = ①配额预警外推（infra/quota.maybe_warn）②周 AI 用量摘要（scheduler/distribution_jobs）
  ——月度绩效口径依赖业务指标，留扩展点（weekly_digest_text 可参数化复用）
- 出网 = httpx trust_env=False（mcp_client.py 同款约定；生产目标域名须在
  deploy/egress/smokescreen.acl.yaml 登记后才能开启 distrib_enabled）
- fail-open：分发是增强面非主链路——渠道未配置/单渠道失败不影响站内信与业务事务
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx

from infra.config import get_settings
from infra.log import get_logger

log = get_logger("distribution")

SEND_TIMEOUT_S = 10.0


@dataclass
class PublishResult:
    """单渠道发送结果（失败不抛——error 随结果返回，调用方可观察）。"""
    channel: str
    success: bool
    message_id: str | None = None
    error: str | None = None


class BasePublisher(ABC):
    """渠道发布器抽象（v4 BasePublisher 的窄化：统一 send 入口 + health_check 探活）。"""
    channel_name: str = "base"

    @abstractmethod
    async def send(self, title: str, text: str) -> PublishResult:
        """发送一条标题+正文；实现必须捕获网络异常并返回失败结果（不得抛出）。"""
        ...

    async def health_check(self) -> bool:
        return True


class WebhookPublisher(BasePublisher):
    """通用 webhook：POST {title, text, ts}；配置 secret 时附 X-Nova-Signature（HMAC-SHA256）。"""
    channel_name = "webhook"

    async def send(self, title: str, text: str) -> PublishResult:
        s = get_settings()
        body = json.dumps({"title": title, "text": text, "ts": int(time.time())},
                          ensure_ascii=False)
        headers = {"Content-Type": "application/json"}
        if s.distrib_webhook_secret:
            sig = hmac.new(s.distrib_webhook_secret.encode(), body.encode(),
                           hashlib.sha256).hexdigest()
            headers["X-Nova-Signature"] = f"sha256={sig}"
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=SEND_TIMEOUT_S) as client:
                resp = await client.post(s.distrib_webhook_url, content=body, headers=headers)
                resp.raise_for_status()
            return PublishResult(self.channel_name, True,
                                 message_id=resp.headers.get("x-request-id"))
        except (httpx.HTTPError, ValueError) as exc:
            return PublishResult(self.channel_name, False, error=str(exc)[:200])


class FeishuPublisher(BasePublisher):
    """飞书自定义机器人（incoming webhook，msg_type=text）。"""
    channel_name = "feishu"

    async def send(self, title: str, text: str) -> PublishResult:
        s = get_settings()
        payload = {"msg_type": "text", "content": {"text": f"{title}\n{text}"[:9000]}}
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=SEND_TIMEOUT_S) as client:
                resp = await client.post(s.distrib_feishu_webhook, json=payload)
                resp.raise_for_status()
            return PublishResult(self.channel_name, True)
        except (httpx.HTTPError, ValueError) as exc:
            return PublishResult(self.channel_name, False, error=str(exc)[:200])


class TelegramPublisher(BasePublisher):
    """Telegram Bot API sendMessage（纯文本——不用 parse_mode，避免转义歧义；4096 字符截断）。"""
    channel_name = "telegram"

    async def send(self, title: str, text: str) -> PublishResult:
        s = get_settings()
        url = f"https://api.telegram.org/bot{s.distrib_telegram_bot_token}/sendMessage"
        payload = {"chat_id": s.distrib_telegram_chat_id,
                   "text": f"{title}\n{text}"[:4096]}
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=SEND_TIMEOUT_S) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            return PublishResult(self.channel_name, True,
                                 message_id=str((data.get("result") or {}).get("message_id") or "") or None)
        except (httpx.HTTPError, ValueError) as exc:
            return PublishResult(self.channel_name, False, error=str(exc)[:200])


def available_channels() -> list[BasePublisher]:
    """按配置实例化已启用的渠道（总开关关闭或渠道未配置 → 空表 = 静默跳过）。"""
    s = get_settings()
    if not s.distrib_enabled:
        return []
    out: list[BasePublisher] = []
    if s.distrib_webhook_url:
        out.append(WebhookPublisher())
    if s.distrib_feishu_webhook:
        out.append(FeishuPublisher())
    if s.distrib_telegram_bot_token and s.distrib_telegram_chat_id:
        out.append(TelegramPublisher())
    return out


async def push(title: str, text: str, *,
               channels: list[BasePublisher] | None = None) -> list[PublishResult]:
    """并发推送全部已配置渠道；单渠道失败随结果返回，不影响其他渠道。"""
    chans = channels if channels is not None else available_channels()
    if not chans:
        return []
    results = await asyncio.gather(*(c.send(title, text) for c in chans),
                                   return_exceptions=True)
    out: list[PublishResult] = []
    for c, r in zip(chans, results):
        if isinstance(r, Exception):
            out.append(PublishResult(c.channel_name, False, error=str(r)[:200]))
            await log.awarning("distribution push failed", channel=c.channel_name, error=str(r)[:200])
        else:
            out.append(r)
    return out


def weekly_digest_text(summary: dict) -> str:
    """周 AI 用量摘要 → 渠道文本（数据源 = llm_calls kind=business；月度绩效可复用此格式）。"""
    routes = summary.get("top_routes") or []
    lines = [
        f"周期：{summary.get('period', '')}",
        f"本周折算 token：{summary.get('cost', 0):,}（调用 {summary.get('calls', 0):,} 次）",
    ]
    if routes:
        lines.append("用量 TOP 路由：" + " / ".join(f"{rk}({int(cost):,})" for rk, cost in routes))
    lines.append("详情见 AI 助手 > 用量看板；额度调整联系平台管理员。")
    return "\n".join(lines)


__all__ = ["PublishResult", "BasePublisher", "WebhookPublisher", "FeishuPublisher",
           "TelegramPublisher", "available_channels", "push", "weekly_digest_text",
           "SEND_TIMEOUT_S"]
