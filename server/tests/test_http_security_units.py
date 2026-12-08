"""Web/API 基线单测（AI_SECURITY §4.1/§4.2/§3.2）：安全头、Origin 双检、来源 IP、会话即时失效、限流原子性。"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from api import deps
from infra import http_security, ratelimit
from infra.http_security import (
    OriginGuardMiddleware,
    SecurityHeadersMiddleware,
    client_ip,
)


def _settings(**kw):
    base = dict(env="dev", trust_proxy=True, allowed_origins="", metrics_token="",
                step_up_window_sec=300)
    base.update(kw)
    return SimpleNamespace(**base)


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(OriginGuardMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/api/v1/ping")
    async def ping():
        return {"ok": True}

    @app.post("/api/v1/ping")
    async def write(request: Request):
        return {"ok": True}

    return app


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(http_security, "get_settings", lambda: _settings())
    return TestClient(_app())


def test_security_headers_present(client):
    r = client.get("/api/v1/ping")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "same-origin"
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"


def test_hsts_only_when_https(monkeypatch):
    monkeypatch.setattr(http_security, "get_settings", lambda: _settings())
    c = TestClient(_app())
    assert "strict-transport-security" not in c.get("/api/v1/ping").headers

    monkeypatch.setattr(http_security, "get_settings", lambda: _settings(env="prod"))
    c2 = TestClient(_app())
    assert "max-age=31536000" in c2.get("/api/v1/ping").headers["strict-transport-security"]


def test_origin_guard_rejects_cross_site_write(monkeypatch):
    monkeypatch.setattr(http_security, "get_settings", lambda: _settings())
    c = TestClient(_app())
    r = c.post("/api/v1/ping", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "SECURITY.ORIGIN_REJECTED"
    # 同源（Host=testserver）放行
    assert c.post("/api/v1/ping", headers={"Origin": "http://testserver"}).status_code == 200
    # 非浏览器客户端不带 Origin：放行（凭据仍在 Authorization 头）
    assert c.post("/api/v1/ping").status_code == 200


def test_origin_guard_allows_browser_same_origin_behind_proxy(monkeypatch):
    """反向代理改写 Host 时（Vite/nginx），浏览器会声明 Sec-Fetch-Site: same-origin。"""
    monkeypatch.setattr(http_security, "get_settings", lambda: _settings())
    c = TestClient(_app())
    r = c.post("/api/v1/ping", headers={"Origin": "http://localhost:5173",
                                        "Sec-Fetch-Site": "same-origin"})
    assert r.status_code == 200


def test_origin_guard_uses_exact_allowlist(monkeypatch):
    monkeypatch.setattr(http_security, "get_settings",
                        lambda: _settings(allowed_origins="https://crm.example.com"))
    c = TestClient(_app())
    assert c.post("/api/v1/ping", headers={"Origin": "https://crm.example.com"}).status_code == 200
    assert c.post("/api/v1/ping", headers={"Origin": "https://crm.example.com.evil"}).status_code == 403


def test_client_ip_prefers_real_ip_only_when_trusted(monkeypatch):
    headers = {"x-real-ip": "203.0.113.9", "x-forwarded-for": "198.51.100.1, 10.0.0.1"}
    from starlette.datastructures import Headers

    monkeypatch.setattr(http_security, "get_settings", lambda: _settings(trust_proxy=True))
    assert client_ip(Headers(headers), "10.0.0.2") == "203.0.113.9"
    monkeypatch.setattr(http_security, "get_settings", lambda: _settings(trust_proxy=False))
    assert client_ip(Headers(headers), "10.0.0.2") == "10.0.0.2"


class _FakeValkey:
    def __init__(self) -> None:
        self.h: dict[str, dict] = {}
        self.counts: dict[str, int] = {}

    async def hgetall(self, key):
        return dict(self.h.get(key, {}))

    async def incr(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    async def expire(self, key, ttl):
        return True


@pytest.mark.anyio
async def test_session_revoked_is_rejected(monkeypatch):
    fake = _FakeValkey()
    monkeypatch.setattr(deps, "get_valkey", lambda: fake)
    fake.h["session:s1"] = {"user_id": "42"}
    await deps._assert_session_active({"sid": "s1", "sub": "42"})  # 有效

    from fastapi import HTTPException

    fake.h.pop("session:s1")  # 强制下线/改密/重放撤销后
    with pytest.raises(HTTPException) as ei:
        await deps._assert_session_active({"sid": "s1", "sub": "42"})
    assert ei.value.status_code == 401
    assert ei.value.detail["code"] == "AUTH.SESSION_REVOKED"


@pytest.mark.anyio
async def test_rate_limit_blocks_after_threshold(monkeypatch):
    fake = _FakeValkey()
    monkeypatch.setattr(ratelimit, "get_valkey", lambda: fake)
    ok1, _ = await ratelimit.allow("login:u", rate_per_min=2)
    ok2, _ = await ratelimit.allow("login:u", rate_per_min=2)
    ok3, retry = await ratelimit.allow("login:u", rate_per_min=2)
    assert ok1 and ok2 and not ok3 and retry >= 1
