"""分发域（P2-5）：外部渠道推送（webhook/飞书/Telegram）——站内通知之外的增强触达面。"""
from .publisher import (
    BasePublisher,
    FeishuPublisher,
    PublishResult,
    TelegramPublisher,
    WebhookPublisher,
    available_channels,
    push,
    weekly_digest_text,
)

__all__ = ["BasePublisher", "PublishResult", "WebhookPublisher", "FeishuPublisher",
           "TelegramPublisher", "available_channels", "push", "weekly_digest_text"]
