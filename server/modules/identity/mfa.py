"""TOTP 第二因子（AI_SECURITY §3.1）：绑定、校验与 step-up 复核。

- 算法：RFC 6238，SHA-1/30s/6 位；±1 窗口容差（时钟漂移）。
- 存储：secret 按 TECH〔T11〕三列制加密（AES-GCM，平台键 tenant 0），不落明文。
- 可选依赖：pyotp 缺失时 `available()` 为 False，调用方必须显式拒绝（不得静默跳过）。
"""
from __future__ import annotations

try:  # 可选依赖：缺失不得让主链 500，但必须让 MFA 校验失败（fail-closed）
    import pyotp
    _AVAILABLE = True
except Exception:  # ImportError / 版本不兼容
    pyotp = None  # type: ignore[assignment]
    _AVAILABLE = False


def available() -> bool:
    return _AVAILABLE


def totp_for_user(user_row) -> object | None:
    """解密并构造 TOTP 实例；未绑定或依赖缺失返回 None。"""
    if not _AVAILABLE or user_row is None or not getattr(user_row, "totp_secret_cipher", None):
        return None
    from infra.security import decrypt_field

    secret = decrypt_field(0, user_row.totp_secret_cipher)  # 平台键（tenant 0）：secret 跨租户一致
    return pyotp.TOTP(secret)


def verify_code(user_row, code: str | None) -> bool:
    totp = totp_for_user(user_row)
    code = (code or "").strip()
    if totp is None or not code:
        return False
    try:
        return bool(totp.verify(code, valid_window=1))
    except Exception:
        return False
