"""文件下载 ticket（AI_SECURITY §5.2）：应用签发的短时凭据，绑定 tenant+file+acl_epoch。

为什么替代 S3 直签 URL：
- S3 预签名一旦签发，权限收回（`sys_tenant.acl_epoch+1`）后仍会在 TTL 内可用；
- 本 ticket 在每次下载时重新比对当前 `acl_epoch`，权限变更即时失效（「打开对象再鉴权」）。
- 代价：下载经 API 流式转发；ticket 仍会出现在 URL（短时、单对象、可撤销），比长效 token 可控。

格式：base64url(payload).base64url(hmac_sha256)，payload 不含任何业务内容。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid

from .config import get_settings

TTL_BY_TIER = {"default": 300, "export": 900, "voice": 3600}


def _key() -> bytes:
    s = get_settings()
    raw = s.field_encryption_key or s.jwt_secret
    return hashlib.sha256(f"nova-file-ticket:{raw}".encode()).digest()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_ticket(tenant_id: int, file_id: int, acl_epoch: int, *, tier: str = "default",
                 one_time: bool | None = None) -> str:
    """签发下载 ticket。

    one_time：敏感对象（导出物等）强制一次性——消费记录存 Valkey（TTL = ticket 剩余有效期），
    同一 ticket 第二次下载直接拒绝（§5.2「一次性使用，敏感对象强制」）。
    """
    ttl = TTL_BY_TIER.get(tier, TTL_BY_TIER["default"])
    if one_time is None:
        one_time = tier == "export"
    payload = {"t": int(tenant_id), "f": int(file_id), "e": int(acl_epoch),
               "x": int(time.time()) + ttl, "a": "get", "j": uuid.uuid4().hex,
               "o": bool(one_time)}
    body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    sig = _b64(hmac.new(_key(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def peek_ticket(token: str) -> dict | None:
    """仅验签并返回载荷（用于从 ticket 取租户后比对当前纪元）；不校验过期/绑定。"""
    try:
        body, sig = token.split(".", 1)
        expect = _b64(hmac.new(_key(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expect):
            return None
        payload = json.loads(_unb64(body))
        return payload if isinstance(payload, dict) else None
    except Exception:
        return None


def verify_ticket(token: str, *, tenant_id: int, file_id: int, acl_epoch: int) -> bool:
    """校验签名、绑定关系、过期时间与当前权限纪元；任一不符即拒。"""
    payload = peek_ticket(token)
    if payload is None:
        return False
    return (int(payload.get("t", 0)) == int(tenant_id)
            and int(payload.get("f", 0)) == int(file_id)
            and int(payload.get("e", -1)) == int(acl_epoch)
            and int(payload.get("x", 0)) >= int(time.time())
            and payload.get("a") == "get")


async def consume_one_time(token: str) -> bool:
    """消费一次性 ticket：首次返回 True，重复返回 False。

    键带 jti，TTL = ticket 剩余有效期 + 60s；fail-closed（缓存不可用 → 拒绝下载），
    与「下载路径本身已依赖 Valkey 会话」的可用性口径一致。
    """
    payload = peek_ticket(token)
    if payload is None or not payload.get("o"):
        return True
    jti = str(payload.get("j") or "")
    if not jti:
        return False
    ttl = max(1, int(payload.get("x", 0)) - int(time.time()) + 60)
    from .cache import get_valkey

    return bool(await get_valkey().set(f"ft:once:{jti}", "1", nx=True, ex=ttl))
