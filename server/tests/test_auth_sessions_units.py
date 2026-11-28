"""P51 会话管理与改密单测：refresh 一次性（rotate）/ 重放撤销 / 会话列表归属 / 改密强制下线。

口径（TECH §7〔T4〕 + SECURITY §3）：refresh 携带 jti（本轮有效标识，Valkey session:{sid}.jti）；
jti 不匹配 = 旧 token 重放 → 会话撤销（401 SESSION.REVOKED）；改密吊销除当前外全部会话。
Valkey 以 InMemory 假对象替换（与既有单测的 DB 标记隔离——本文件不触 DB）。
"""
from __future__ import annotations

import time
import uuid

import pytest

from api.routes import auth as auth_routes
from infra.security import issue_access_token, issue_refresh_token, new_session_id


class FakeValkey:
    """最小 Redis 语义：hgetall/hset/sadd/srem/smembers/delete/expire/get/set。"""

    def __init__(self) -> None:
        self.h: dict[str, dict] = {}
        self.sets: dict[str, set] = {}
        self.kv: dict[str, str] = {}

    async def hset(self, key, mapping=None, **kw):
        self.h.setdefault(key, {}).update(mapping or {})

    async def hgetall(self, key):
        return dict(self.h.get(key, {}))

    async def hget(self, key, field):
        return self.h.get(key, {}).get(field)

    async def sadd(self, key, *members):
        self.sets.setdefault(key, set()).update(members)

    async def srem(self, key, *members):
        self.sets.setdefault(key, set()).difference_update(members)

    async def smembers(self, key):
        return self.sets.get(key, set())

    async def delete(self, key):
        n = (key in self.h) + (key in self.kv)
        self.h.pop(key, None)
        self.kv.pop(key, None)
        return n

    async def expire(self, key, ttl):
        return True

    async def get(self, key):
        return self.kv.get(key)

    async def set(self, key, val, ex=None):
        self.kv[key] = val


@pytest.fixture()
def v(monkeypatch):
    fake = FakeValkey()
    monkeypatch.setattr("infra.cache.get_valkey", lambda: fake)
    monkeypatch.setattr(auth_routes, "_valkey_for_test", fake, raising=False)
    return fake


def _mk_session(v: FakeValkey, user_id: int = 101) -> tuple[str, str, str]:
    """造一个已登录会话：返回 (sid, refresh_token, jti)。"""
    sid = new_session_id()
    jti = uuid.uuid4().hex
    v.h[f"session:{sid}"] = {"user_id": user_id, "jti": jti, "ua": "test", "ip": "127.0.0.1",
                             "login_at": int(time.time())}
    v.sets[f"user_sessions:{user_id}"] = {sid}
    return sid, issue_refresh_token(user_id, sid, jti), jti


@pytest.mark.anyio
async def test_refresh_rotates_jti(v):
    """首次刷新：jti 匹配 → rotate 新 jti；新 token 可用、旧 token 已失效。"""
    sid, token, jti = _mk_session(v)
    resp = await auth_routes.refresh({"refresh_token": token}, session=None)
    new_token = resp["data"]["refresh_token"]
    assert new_token != token
    new_jti = v.h[f"session:{sid}"]["jti"]
    assert new_jti != jti  # rotate 生效——旧 jti 已被覆盖


@pytest.mark.anyio
async def test_replay_revokes_session(v):
    """重放旧 token（rotate 后再用旧值）→ 会话撤销 401 SESSION.REVOKED，一次性语义成立。"""
    sid, token, _ = _mk_session(v)
    await auth_routes.refresh({"refresh_token": token}, session=None)  # 第一次：rotate
    with pytest.raises(Exception) as ei:
        await auth_routes.refresh({"refresh_token": token}, session=None)  # 重放
    assert getattr(ei.value, "status_code", None) == 401
    assert "SESSION_REVOKED" in str(ei.value.detail)
    assert f"session:{sid}" not in v.h  # 会话已删——重放防线生效
    assert sid not in v.sets.get("user_sessions:101", set())


@pytest.mark.anyio
async def test_legacy_token_without_jti_rejected(v):
    """存量无 jti token（上线前签发）→ 401（一次性上线的一次性切换）。"""
    sid = new_session_id()
    v.h[f"session:{sid}"] = {"user_id": 101, "jti": uuid.uuid4().hex}
    v.sets["user_sessions:101"] = {sid}
    legacy = issue_refresh_token(101, sid)  # 无 jti
    with pytest.raises(Exception) as ei:
        await auth_routes.refresh({"refresh_token": legacy}, session=None)
    assert getattr(ei.value, "status_code", None) == 401


@pytest.mark.anyio
async def test_list_sessions_marks_current_and_cleans_expired(v):
    """会话列表：标记当前会话；过期残留（h 明细已删）自动清理不出列。"""
    sid, _, _ = _mk_session(v)
    stale_sid = new_session_id()
    v.sets["user_sessions:101"].add(stale_sid)  # 明细已不存在的残留
    principal = type("P", (), {"user_id": 101, "sid": sid})()
    resp = await auth_routes.list_sessions(principal)
    items = resp["data"]
    assert len(items) == 1 and items[0]["sid"] == sid and items[0]["current"] is True
    assert stale_sid not in v.sets["user_sessions:101"]  # 残留已清


@pytest.mark.anyio
async def test_revoke_all_keeps_current(v):
    """revoke-all：除当前会话外全部下线；当前会话保持。"""
    sid, _, _ = _mk_session(v)
    other = new_session_id()
    v.h[f"session:{other}"] = {"user_id": 101, "jti": "x"}
    v.sets["user_sessions:101"].add(other)
    principal = type("P", (), {"user_id": 101, "sid": sid})()
    resp = await auth_routes.revoke_all_sessions(principal)
    assert resp["data"]["revoked"] == [other]
    assert f"session:{sid}" in v.h and f"session:{other}" not in v.h


@pytest.mark.anyio
async def test_change_password_revokes_others(v, monkeypatch):
    """改密：旧密码错 → 400；成功 → hash 更新 + 除当前外会话全部下线。"""
    from argon2 import PasswordHasher

    ph = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    old_hash = ph.hash("OldPass123")
    sid, _, _ = _mk_session(v)
    other = new_session_id()
    v.h[f"session:{other}"] = {"user_id": 101, "jti": "x"}
    v.sets["user_sessions:101"].add(other)

    class FakeUser:
        def __init__(self):
            self.password_hash = old_hash

    user_obj = FakeUser()

    class FakeSession:
        async def get(self, model, pk):
            return user_obj

        async def commit(self):
            return None

    principal = type("P", (), {"user_id": 101, "sid": sid, "membership_id": 1})()
    # 旧密码错
    with pytest.raises(Exception) as ei:
        await auth_routes.change_password(
            type("B", (), {"old_password": "wrong", "new_password": "NewPass1234"})(),
            request=None, session=FakeSession(), principal=principal)
    assert getattr(ei.value, "status_code", None) == 400
    # 成功
    monkeypatch.setattr(auth_routes.identity, "verify_password",
                        lambda plain, hashed: plain == "OldPass123")
    monkeypatch.setattr(auth_routes.identity, "hash_password", lambda plain: f"argon2::{plain}")
    resp = await auth_routes.change_password(
        type("B", (), {"old_password": "OldPass123", "new_password": "NewPass1234"})(),
        request=None, session=FakeSession(), principal=principal)
    assert resp["data"]["revoked_sessions"] == [other]
    assert user_obj.password_hash == "argon2::NewPass1234"
    assert f"session:{sid}" in v.h  # 当前会话保持


# ---------------- P51 完整版：MFA（TOTP）接线单测 ----------------

def test_totp_now_binds_and_verifies(monkeypatch):
    """_totp_now：未绑定 → None；已绑定 → 解密构造 TOTP，verify ±1 窗口语义可用。"""
    import pyotp

    from infra.security import encrypt_field

    class U:
        totp_secret_cipher = None
        totp_enabled = 0

    assert auth_routes._totp_now(U()) is None  # 未绑定
    secret = pyotp.random_base32()
    U.totp_secret_cipher = encrypt_field(0, secret)
    U.totp_enabled = 1
    totp = auth_routes._totp_now(U())
    assert totp is not None and totp.verify(totp.now())  # 当前码通过
    assert not totp.verify("000000", valid_window=0)  # 错误码拒绝（容差 0）


def test_consent_types_covered():
    """同意类型闭集：轨迹/OCR/语音/通讯录/隐私政策——与 PRD〔R63〕逐项同意口径一致。"""
    assert set(auth_routes.CONSENT_TYPES) == {"track", "ocr", "asr", "contacts", "privacy_policy"}
