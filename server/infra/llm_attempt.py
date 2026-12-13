"""LLM attempt 观测与端点凭证（HM5/HM6/HM8/HM9 的执行体——从 llm_gateway 抽出，
满足文件大小棘轮；语义与原位实现逐行等价）。

- attempt 观测（HM5/HM6/HM9）：infra 不可 import ai——观察者由 ai 层注入
  （ai/runlog/attempt_events.py），ContextVar 按 asyncio 上下文隔离；观察者异常一律吞掉。
- 装配指纹（HM6）：payload 只含指纹与小体量字段，正文不落。
- 端点密钥（HM8）：$ENV:/$REF: 引用 + 旧形态裸环境变量名；每次调用实时解析不缓存；
  fail-closed（解析失败 = 无凭证，鉴权失败显式暴露）。
"""
from __future__ import annotations

import hashlib
import json
import os
from contextvars import ContextVar
from typing import Any

_attempt_observer: ContextVar = ContextVar("nova_llm_attempt_observer", default=None)


def set_attempt_observer(fn):
    """注册当前上下文的 attempt 观察者，返回 token 供 reset。"""
    return _attempt_observer.set(fn)


def reset_attempt_observer(token) -> None:
    _attempt_observer.reset(token)


async def emit_attempt(payload: dict) -> None:
    """回调观察者（无观察者/异常皆静默）；payload 必须 JSON-native 小体量字段。"""
    fn = _attempt_observer.get()
    if fn is None:
        return
    import asyncio

    try:
        res = fn(payload)
        if asyncio.iscoroutine(res):
            await res
    except Exception as exc:  # noqa: BLE001 —— 留痕失败只记 debug，不改调用语义
        from .log import get_logger

        await get_logger("llm_gateway").adebug("attempt observer swallowed", error=str(exc))


def payload_digest(obj: Any) -> str:
    """装配指纹（HM6）：规范化 JSON 后 sha256 前 16 位；不含正文内容。"""
    blob = json.dumps(obj or {}, ensure_ascii=False, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()[:16]


def request_header_payload(*, route_key, endpoint_id, tools, skill_version, agent_id,
                           max_tokens, temperature, response_json=False,
                           state_truncated=None, call_data_class=None,
                           candidates=None, streaming=False, request_meta=None) -> dict:
    """HM6 请求快照 payload（装配指纹，正文与用户数据不落）。

    request_meta（CC5）：调用方补充的装配元数据（如 scheduler_mode / parallel_group_sizes），
    只允许追加、不允许覆盖已有观测字段（防止调用方伪造 route/tool 指纹）。
    """
    payload = {
        "event": "request_header",
        "route_key": route_key, "endpoint_id": endpoint_id,
        "tool_schema_set_hash": payload_digest(tools),
        "skill_version": skill_version, "agent_id": agent_id,
        "max_tokens": max_tokens, "temperature": temperature,
        "response_json": bool(response_json), "state_truncated": state_truncated,
        "call_data_class": call_data_class,
        "streaming": bool(streaming),
        "candidates": candidates,
    }
    for key, value in dict(request_meta or {}).items():
        payload.setdefault(str(key), value)
    return payload


def attempt_payload(**fields) -> dict:
    """HM5 attempt payload（event=llm_attempt + 字段）。"""
    return {"event": "llm_attempt", **fields}


def stream_interrupt_payload(**fields) -> dict:
    """HM9 流式中断 payload（event=stream_interrupt + 字段）。"""
    return {"event": "stream_interrupt", **fields}


def llm_api_key_sync(ep: dict) -> str:
    """端点密钥（同步旧形态）：仅 $ENV: 语义——兼容保留，生产路径走 resolve_endpoint_api_key。"""
    if ep.get("kind") == "dev":
        return os.environ.get("NOVA_LLM_LOCAL_KEY", "dev-local-key")
    return os.environ.get(ep.get("api_key_env") or "NOVA_LLM_CLOUD_KEY", "")


async def resolve_endpoint_api_key(ep: dict, tenant_id: int | None = None) -> str:
    """端点密钥（HM8 凭证引用模式）：api_key_env 支持 `$ENV:VAR` / `$REF:name` /
    旧形态裸环境变量名三种形态；每次调用实时解析、绝不缓存——轮换凭证下一个请求即生效。
    解析失败返回空串（fail-closed：鉴权失败显式暴露，不伪造默认密钥）。
    """
    if ep.get("kind") == "dev":
        return os.environ.get("NOVA_LLM_LOCAL_KEY", "dev-local-key")
    from .credentials import resolve_credential

    ref = ep.get("api_key_env") or "NOVA_LLM_CLOUD_KEY"
    try:
        return await resolve_credential(ref, tenant_id) or ""
    except Exception as exc:  # noqa: BLE001 —— 解析失败告警后按无凭证处理（调用将显式 401）
        from .log import get_logger

        await get_logger("llm_gateway").awarning("credential resolve failed (fail-closed)",
                                                 endpoint_id=ep.get("endpoint_id"), error=str(exc))
        return ""


__all__ = ["set_attempt_observer", "reset_attempt_observer", "emit_attempt", "payload_digest",
           "request_header_payload", "attempt_payload", "stream_interrupt_payload",
           "llm_api_key_sync", "resolve_endpoint_api_key"]
