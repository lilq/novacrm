"""安全基础设施单元：Argon2id、JWT、敏感字段三列制（TECH 〔T11〕）。"""

import time

from infra.security import (
    blind_index,
    decode_access_token,
    decrypt_field,
    encrypt_field,
    hash_password,
    issue_access_token,
    mask_mobile,
    new_session_id,
    verify_password,
)


def test_password_hash_verify_roundtrip():
    h = hash_password("QaPass1234")
    assert verify_password("QaPass1234", h)
    assert not verify_password("wrong", h)


def test_jwt_contains_only_sub_sid_exp():
    """JWT 只含 sub/sid/typ/iat/exp/auth_time（角色不进 JWT，TECH §7〔T4〕）。"""
    tok = issue_access_token(12345, "sid-abc")
    payload = decode_access_token(tok)
    assert set(payload.keys()) == {"sub", "sid", "typ", "iat", "exp", "auth_time"}
    assert payload["sub"] == "12345"
    assert payload["typ"] == "access"


def test_refresh_token_cannot_be_used_as_access():
    """refresh token（30 天）不得通过 access 校验——否则一次性轮换与家族撤销失效。"""
    from infra.security import issue_refresh_token

    refresh = issue_refresh_token(12345, "sid-abc", "jti-1")
    assert decode_access_token(refresh) is None


def test_jwt_expired_rejected():
    tok = issue_access_token(1, "s", ttl_min=-1)
    time.sleep(0.01)
    assert decode_access_token(tok) is None


def test_field_encryption_roundtrip():
    """AES-256-GCM 按租户派生：同租户可解、跨租户不可解。"""
    ct = encrypt_field(1001, "13812345678")
    assert decrypt_field(1001, ct) == "13812345678"
    import pytest

    from cryptography.exceptions import InvalidTag

    with pytest.raises(InvalidTag):
        decrypt_field(2002, ct)  # 租户隔离
    assert ct != encrypt_field(1001, "13812345678")  # nonce 随机，密文不重


def test_blind_index_deterministic_and_tenant_bound():
    a = blind_index(1001, "13812345678")
    assert a == blind_index(1001, "13812345678")  # 精确查找可等值比对
    assert a != blind_index(1002, "13812345678")  # 租户域分离
    assert len(a) == 64


def test_mask_mobile_formats():
    assert mask_mobile("13812345678") == "138****5678"
    assert mask_mobile("+86 138-1234-5678") == "138****5678"  # 剔除国家码后掩码
    assert mask_mobile("12345") == "*2345"
    assert mask_mobile("1234") == "****"  # ≤4 位整体掩码（无零星号裸露）
    assert mask_mobile("12") == "****"


def test_new_session_id_unique():
    assert new_session_id() != new_session_id()
