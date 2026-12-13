"""安全基础设施：Argon2id 口令、JWT（access/refresh 类型隔离）、敏感字段三列制（TECH 〔T11〕）。

- 密码：Argon2id m=64MB t=3 p=4（SECURITY §3〔N127〕）
- JWT：sub(user_id)/sid(会话)/typ(access|refresh)/iat/exp，15min（TECH §7〔T4〕）；角色不进 JWT
  `typ` 隔离是硬约束：refresh token 30 天有效，若不校验类型即可被当成 access token 使用，
  一次性轮换与家族撤销形同虚设（AI_SECURITY §3.2）。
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

def issue_access_token(user_id: int, sid: str, ttl_min: int | None = None,
                       *, amr: list[str] | None = None, auth_time: int | None = None) -> str:
    """签发 access token。

    amr/auth_time 供 step-up 判定（SECURITY §3.2：敏感动作需近 5 分钟内的第二因子会话）：
    登录时带 `amr=["pwd"]` 或 `["pwd","otp"]`，认证时间由 `auth_time` 记录。
    """
    import jwt

    s = get_settings()
    now = int(time.time())
    payload = {"sub": str(user_id), "sid": sid, "typ": "access", "iat": now,
               "exp": now + (ttl_min or s.jwt_access_ttl_min) * 60}
    if amr:
        payload["amr"] = list(amr)
    payload["auth_time"] = int(auth_time if auth_time is not None else now)
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict | None:
    """只接受 typ=access 的令牌；refresh token（30 天）不得作为 access 使用。"""
    import jwt

    s = get_settings()
    keys = [s.jwt_secret] + ([s.jwt_secret_previous] if s.jwt_secret_previous else [])
    payload = None
    for key in keys:
        try:
            payload = jwt.decode(token, key, algorithms=["HS256"])
            break
        except jwt.PyJWTError:
            continue
    if payload is None or payload.get("typ") != "access" or not payload.get("sid"):
        return None
    return payload


def issue_refresh_token(user_id: int, sid: str, jti: str | None = None, *,
                        amr: list[str] | None = None, auth_time: int | None = None) -> str:
    """refresh token（TECH §7〔T4〕：30 天 + **一次性**——jti 为本轮有效标识，
    存 Valkey session:{sid}；rotate 后旧 jti 失效，重放旧 token → 会话撤销）。

    amr/auth_time 随登录态延续：刷新签发的 access token 仍能表达「本会话是否完成过第二因子」，
    避免 MFA 用户在 refresh 后无谓地丢失 step-up 资格（`typ=refresh` 仍禁止当 access 使用）。

    jti=None 仅为兼容签名；auth.refresh 强校验 jti，缺失即 401。"""
    import jwt

    s = get_settings()
    now = int(time.time())
    payload = {"sub": str(user_id), "sid": sid, "typ": "refresh", "exp": now + s.jwt_refresh_ttl_day * 86400}
    if jti:
        payload["jti"] = jti
    if amr:
        payload["amr"] = list(amr)
    if auth_time:
        payload["auth_time"] = int(auth_time)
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
    except Exception:  # noqa: S110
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


# ---------------- 生产启动断言（SECURITY §3/§7.1：弱密钥不得进入生产） ----------------

_WEAK_JWT_SECRETS = {"", "dev-only-change-me", "changeme", "secret", "test"}
_WEAK_OBJECT_SECRETS = {"", "nova_secret", "minio", "changeme"}
_WEAK_FIELD_KEYS = {"", "dev-only-32-bytes-base64-key!!", "changeme", "test"}


def assert_production_secrets() -> None:
    """生产环境密钥强度断言：不满足即拒绝启动（fail-closed）。

    理由：默认值/短密钥一旦随镜像或 .env.example 进入生产，JWT 可被离线爆破后伪造任意
    `sub`——判定链、双人确认、审计归因全部建立在 token 可信之上（AI_SECURITY §3、§7.1）。
    dev/staging 只告警不阻断，避免本地开发被配置卡死。
    """
    s = get_settings()
    if s.env != "prod":
        return
    problems: list[str] = []
    if s.jwt_secret in _WEAK_JWT_SECRETS or len(s.jwt_secret) < 32:
        problems.append("NOVA_JWT_SECRET 必须为 ≥32 字符的非默认值")
    if s.field_encryption_key in _WEAK_FIELD_KEYS or len(s.field_encryption_key) < 32:
        problems.append("NOVA_FIELD_ENCRYPTION_KEY 必须配置 ≥32 字符的非默认密钥（敏感字段加密）")
    if s.blind_index_key and len(s.blind_index_key) < 32:
        problems.append("NOVA_BLIND_INDEX_KEY 必须 ≥32 字符")
    if len(s.audit_anchor_key) < 32:
        problems.append("NOVA_AUDIT_ANCHOR_KEY 必须独立配置且 ≥32 字符（锚点签名不得复用数据密钥）")
    if s.s3_secret_key in _WEAK_OBJECT_SECRETS:
        problems.append("NOVA_S3_SECRET_KEY 不得使用默认值")
    if problems:
        raise RuntimeError("生产安全配置不满足基线：" + "；".join(problems))
