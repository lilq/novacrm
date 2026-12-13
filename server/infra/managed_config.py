"""CC19 托管配置：签名快照、版本、ETag 与回滚（HMAC-SHA256，零新增依赖）。

- 只覆盖 AI 开关默认值 / 端点路由权重 / 端点配置快照；不覆盖业务规则与权限表；
- 配置快照签名后入库，应用前验签；校验失败 → 拒绝应用并保留旧版本；
- 回滚 = 把旧版本 payload 复制为新的 active 版本（不删除历史，审计可追溯）；
- payload 禁止可执行代码/任意脚本 URL/HTML。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .snowflake import new_id

MAX_PAYLOAD_BYTES = 64 * 1024
SCOPES = ("kill_switch", "ai_flags", "endpoint_config", "route_weights")
_FORBIDDEN_KEYS = {"script", "html", "code", "exec", "eval", "onload", "onclick"}


class ManagedConfigError(ValueError):
    pass


def signing_key() -> bytes:
    key = os.environ.get("NOVA_MANAGED_CONFIG_KEY", "")
    if not key:
        raise ManagedConfigError("NOVA_MANAGED_CONFIG_KEY 未配置：托管配置签名/验签 fail-closed")
    return key.encode("utf-8")


def canonical(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def etag_of(payload: dict) -> str:
    return hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()[:32]


def sign_payload(payload: dict) -> str:
    return hmac.new(signing_key(), canonical(payload).encode("utf-8"),
                    hashlib.sha256).hexdigest()


def verify_payload(payload: dict, signature: str) -> bool:
    try:
        return hmac.compare_digest(sign_payload(payload), signature or "")
    except ManagedConfigError:
        return False


def _assert_safe(value: Any, path: str = "") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in _FORBIDDEN_KEYS:
                raise ManagedConfigError(f"配置含禁止键 {path}.{key}")
            _assert_safe(item, f"{path}.{key}")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            _assert_safe(item, f"{path}[{i}]")
    elif isinstance(value, str):
        lowered = value.strip().lower()
        if lowered.startswith(("javascript:", "file:", "data:text/html")):
            raise ManagedConfigError(f"配置含非法 URL/脚本：{path}")


def validate(scope: str, payload: dict) -> dict:
    if scope not in SCOPES:
        raise ManagedConfigError(f"未知配置 scope {scope}（{SCOPES}）")
    if not isinstance(payload, dict):
        raise ManagedConfigError("payload 必须是对象")
    raw = canonical(payload)
    if len(raw.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise ManagedConfigError(f"payload 超过 {MAX_PAYLOAD_BYTES} 字节")
    _assert_safe(payload)
    return payload


async def publish(session: AsyncSession, *, scope: str, payload: dict, actor_id: int,
                  approved_by: int | None = None) -> dict:
    validate(scope, payload)
    row = (await session.execute(text(
        "SELECT coalesce(max(version), 0) AS v FROM ai_managed_config WHERE scope = :s"),
        {"s": scope})).mappings().one()
    version = int(row["v"]) + 1
    signature = sign_payload(payload)
    await session.execute(text(
        "UPDATE ai_managed_config SET active = false WHERE scope = :s AND active = true"),
        {"s": scope})
    await session.execute(text(
        "INSERT INTO ai_managed_config (id, scope, version, payload, signature, etag, active, "
        "created_by, approved_by, created_at) VALUES (:id, :s, :v, CAST(:p AS jsonb), :sig, "
        ":etag, true, :by, :appr, now())"),
        {"id": new_id(),
         "s": scope, "v": version, "p": canonical(payload), "sig": signature,
         "etag": etag_of(payload), "by": actor_id, "appr": approved_by})
    await session.commit()
    return {"scope": scope, "version": version, "etag": etag_of(payload),
            "signature": signature, "active": True}


async def get_active(session: AsyncSession, scope: str) -> dict | None:
    row = (await session.execute(text(
        "SELECT scope, version, payload, signature, etag FROM ai_managed_config "
        "WHERE scope = :s AND active = true LIMIT 1"), {"s": scope})).mappings().first()
    if row is None:
        return None
    if not verify_payload(dict(row["payload"] or {}), row["signature"]):
        raise ManagedConfigError(f"scope {scope} 当前版本签名校验失败（拒绝应用）")
    return {"scope": row["scope"], "version": int(row["version"]),
            "payload": dict(row["payload"] or {}), "etag": row["etag"]}


async def list_versions(session: AsyncSession, scope: str, limit: int = 20) -> list[dict]:
    rows = (await session.execute(text(
        "SELECT scope, version, etag, active, created_by, approved_by, created_at "
        "FROM ai_managed_config WHERE scope = :s ORDER BY version DESC LIMIT :n"),
        {"s": scope, "n": max(1, min(limit, 100))})).mappings().all()
    return [{"scope": r["scope"], "version": int(r["version"]), "etag": r["etag"],
             "active": bool(r["active"]), "created_by": r["created_by"],
             "approved_by": r["approved_by"],
             "created_at": r["created_at"].isoformat() if r["created_at"] else None}
            for r in rows]


async def rollback(session: AsyncSession, *, scope: str, version: int,
                   actor_id: int, approved_by: int | None = None) -> dict:
    row = (await session.execute(text(
        "SELECT payload FROM ai_managed_config WHERE scope = :s AND version = :v"),
        {"s": scope, "v": version})).mappings().first()
    if row is None:
        raise ManagedConfigError(f"版本不存在：{scope}@{version}")
    return await publish(session, scope=scope, payload=dict(row["payload"] or {}),
                         actor_id=actor_id, approved_by=approved_by or actor_id)


__all__ = ["SCOPES", "MAX_PAYLOAD_BYTES", "ManagedConfigError", "canonical", "etag_of",
           "sign_payload", "verify_payload", "validate", "publish", "get_active",
           "list_versions", "rollback"]
