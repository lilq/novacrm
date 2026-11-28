"""安全基础设施：Argon2id 口令、JWT（只含 sub/sid/exp）、敏感字段三列制（TECH 〔T11〕）。

- 密码：Argon2id m=64MB t=3 p=4（SECURITY §3〔N127〕）
- JWT：只含 sub(user_id)/sid(会话)/exp，15min（TECH §7〔T4〕）；角色不进 JWT
- 敏感字段：*_cipher(AES-GCM) / *_hash(HMAC-SHA256 盲索引) / *_mask；业务代码只读 mask
"""

import base64
import hashlib
import hmac
import os
import time
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes

from .config import get_settings

_ph = PasswordHasher(
    time_cost=get_settings().argon2_time_cost,
    memory_cost=get_settings().argon2_memory_cost,
    parallelism=get_settings().argon2_parallelism,
)


def hash_password(plain: str) -> str:
    return _ph.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, plain)
    except VerifyMismatchError:
        return False


# ---------------- JWT ----------------

def issue_access_token(user_id: int, sid: str, ttl_min: int | None = None) -> str:
    import jwt

    s = get_settings()
    now = int(time.time())
    payload = {"sub": str(user_id), "sid": sid, "exp": now + (ttl_min or s.jwt_access_ttl_min) * 60}
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict | None:
    import jwt

    try:
        return jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


def issue_refresh_token(user_id: int, sid: str, jti: str | None = None) -> str:
    """refresh token（TECH §7〔T4〕：30 天 + **一次性**——jti 为本轮有效标识，
    存 Valkey session:{sid}；rotate 后旧 jti 失效，重放旧 token → 会话撤销）。

    jti=None 仅为兼容签名；auth.refresh 强校验 jti，缺失即 401。"""
    import jwt

    s = get_settings()
    now = int(time.time())
    payload = {"sub": str(user_id), "sid": sid, "typ": "refresh", "exp": now + s.jwt_refresh_ttl_day * 86400}
    if jti:
        payload["jti"] = jti
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def new_session_id() -> str:
    return uuid.uuid4().hex


# ---------------- 敏感字段三列制（TECH 〔T11〕） ----------------

def _master_key_bytes() -> bytes:
    raw = get_settings().field_encryption_key
    if not raw:
        raise RuntimeError("NOVA_FIELD_ENCRYPTION_KEY 未配置（I0 起敏感字段必须加密存储）")
    # 允许直接给 32 字节 base64，或任意口令字符串 HKDF 派生
    try:
        data = base64.b64decode(raw)
        if len(data) == 32:
            return data
    except Exception:
        pass
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"nova-field-enc").derive(raw.encode())


def _blind_key_bytes() -> bytes:
    raw = get_settings().blind_index_key or get_settings().field_encryption_key
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"nova-blind-index").derive(raw.encode())


def derive_tenant_key(tenant_id: int) -> bytes:
    """按租户派生字段加密密钥（OpenBao I8 落地前的环境密钥过渡口径，TECH 〔T11〕）。"""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"nova", info=f"tenant:{tenant_id}".encode()).derive(
        _master_key_bytes()
    )


def encrypt_field(tenant_id: int, plaintext: str) -> bytes:
    """AES-256-GCM；nonce 12 字节随机，密文格式 nonce||ct。"""
    key = derive_tenant_key(tenant_id)
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, plaintext.encode(), None)


def decrypt_field(tenant_id: int, ciphertext: bytes) -> str:
    key = derive_tenant_key(tenant_id)
    nonce, ct = ciphertext[:12], ciphertext[12:]
    return AESGCM(key).decrypt(nonce, ct, None).decode()


def blind_index(tenant_id: int, plaintext: str) -> str:
    """HMAC-SHA256 盲索引，精确查找与查重用；输出 hex64。"""
    key = _blind_key_bytes()
    return hmac.new(key, f"{tenant_id}:{plaintext}".encode(), hashlib.sha256).hexdigest()


def mask_mobile(plaintext: str) -> str:
    """138****1234 形态（TECH 〔T11〕示例）；带国际区号（如 +86）时取末 11 位再掩码。"""
    digits = "".join(ch for ch in plaintext if ch.isdigit())
    if len(digits) > 11:
        digits = digits[-11:]  # 剔除国家码等前缀（+86 …）
    if len(digits) == 11:
        return digits[:3] + "****" + digits[7:]
    if len(digits) >= 5:
        return "*" * (len(digits) - 4) + digits[-4:]
    return "****"  # 过短（≤4 位）整体掩码，避免零星号裸露
