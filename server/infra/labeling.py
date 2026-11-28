"""AI 生成内容标识（〔R50〕/〔R83〕/ GB 45438-2025；2026-11-28 核查补运行时实现）。

显式标识 = 页面/交付物上的「AI 生成」徽标（前端 AiBadge 组件，不可自助关闭）；
**隐式标识** = 内容元数据三要素，随内容落库/落盘，不可被展示层剥离：
  - producer_code：生成者代码（模型端点 + 系统标识）
  - content_id：内容指纹（sha256，改动即失配——防删除/篡改的检测锚）
  - attr：属性声明（生成时间、run_id/trace_id 溯源链、证据等级）

消费：AI 交付物导出（标书 docx 等）写 core_properties；派生层/答案层响应带 ai_generated
字段（属性声明的 API 面）。此处提供统一 helper，避免各导出点自造口径。
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime


def ai_content_meta(*, producer: str, content: str | bytes, run_id: int | str | None = None,
                    trace_id: str | None = None, evidence_tier: str = "production") -> dict:
    """隐式三要素（producer_code / content_id / attr）。content 变更 → content_id 失配（可检）。"""
    if isinstance(content, bytes):
        cid = hashlib.sha256(content).hexdigest()
    else:
        cid = hashlib.sha256(json.dumps(content, ensure_ascii=False).encode("utf-8")).hexdigest()
    return {
        "producer_code": producer,                      # 生成者（系统+端点，GB45438 三要素之一）
        "content_id": f"ai-{cid[:32]}",                 # 内容指纹
        "attr": {                                       # 属性声明
            "generated": True,
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "run_id": str(run_id) if run_id else None,
            "trace_id": trace_id,
            "evidence_tier": evidence_tier,
            "standard": "GB 45438-2025 / 人工智能生成合成内容标识办法",
        },
    }


def apply_docx_meta(doc, meta: dict) -> None:
    """隐式标识写入 docx core_properties（展示层剥离不掉——文档属性随文件走）。

    不得提供删除/篡改标识的能力〔R50〕：导出路径无条件写入，无开关。"""
    cp = doc.core_properties
    cp.author = meta["producer_code"]
    cp.last_modified_by = meta["producer_code"]
    cp.comments = json.dumps(meta["attr"], ensure_ascii=False)
    cp.keywords = meta["content_id"]  # content_id 落 keywords（OpenXML 核心属性无专用 id 字段）
    cp.category = "ai_generated"
