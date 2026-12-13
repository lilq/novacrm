"""CC2 工具结果三层治理：4k 预览 / 大结果落盘 / 上下文只留摘要 + 指针。

口径：
- ≤ PREVIEW_CHARS：原样回填（与 v1 行为一致）；
- > PREVIEW_CHARS：全文落对象存储（S3 优先，dev 本地兜底），上下文只回
  `{truncated, summary, file_ref, chars, digest}`；模型可经 `artifact.get` 按需回查；
- 落盘失败：显式 `spill_error` + 截断摘要，绝不静默丢弃；
- 字段治理（hidden/masked/aggregate_only）在进入 governor 前已由 ToolRegistry.stage_post
  执行，因此落盘内容与出口治理同口径；`artifact.get` 仍按 tenant/run 再鉴权。
"""
from __future__ import annotations

import hashlib
import json

from infra.storage import put_object

PREVIEW_CHARS = 4000
MAX_SUMMARY_CHARS = 2000


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _summary(result: object, dumped: str) -> dict | str:
    """结构化摘要：保留决策/分页/引用字段，列表截断到 5 条。"""
    if not isinstance(result, dict):
        return dumped[:MAX_SUMMARY_CHARS]
    keep: dict = {}
    for k in ("ok", "error", "code", "next_cursor", "citations", "hits", "items",
              "answer", "refused", "degraded", "taint", "total", "count"):
        if k in result:
            v = result[k]
            if isinstance(v, list):
                keep[k] = v[:5]
            elif isinstance(v, (str, int, float, bool)) or v is None:
                keep[k] = v
    if not keep:
        return dumped[:MAX_SUMMARY_CHARS]
    text = json.dumps(keep, ensure_ascii=False, default=str)
    if len(text) > MAX_SUMMARY_CHARS:
        return text[:MAX_SUMMARY_CHARS]
    return keep


def govern(tool_id: str, result: object, *, tenant_id: int, run_id: int) -> object:
    """把工具结果压成「预览 + 指针」；小结果原样返回。"""
    dumped = json.dumps(result, ensure_ascii=False, default=str)
    if len(dumped) <= PREVIEW_CHARS:
        return result
    digest = _digest(dumped)
    try:
        raw = dumped.encode("utf-8")
        # object_id 由 run/tool/digest 决定：同一结果重复落盘幂等覆盖
        object_id = int(hashlib.sha256(
            f"{tenant_id}:{run_id}:{tool_id}:{digest}".encode()).hexdigest()[:15], 16)
        key, sha = put_object(tenant_id, object_id, raw, purpose="tool-results",
                              original_name=f"{tool_id.replace('.', '_')}.json")
        return {
            "truncated": True,
            "summary": _summary(result, dumped),
            "file_ref": key,
            "chars": len(dumped),
            "digest": (sha or digest)[:16],
        }
    except Exception as exc:  # noqa: BLE001 —— 落盘失败显式降级，不阻断 run
        return {
            "truncated": True,
            "summary": dumped[:MAX_SUMMARY_CHARS],
            "chars": len(dumped),
            "digest": digest,
            "spill_error": str(exc)[:200],
        }


__all__ = ["PREVIEW_CHARS", "MAX_SUMMARY_CHARS", "govern"]
