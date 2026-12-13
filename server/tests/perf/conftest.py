"""性能/专项测试公共夹具（PERF_DESIGN §10〔P11〕；pytest -m perf，nightly 轨道）。

fail-closed 语义：无活栈时**显式 skip 并留 reason**（pytest.ini marker 约定）；
NOVA_PERF_REQUIRED=1 时无栈直接 FAIL（nightly 期望栈在线的场景用它把 skip 升级为红，
防「环境坏了→全部 skip→绿灯假象」——对齐 G4 的 insufficient_evidence fail-closed 思想）。
"""

import os

import httpx
import pytest

BASE = os.environ.get("NOVA_PERF_BASE", "http://127.0.0.1/api/v1")
EMAIL = os.environ.get("PERF_EMAIL", "demo@nova.cn")
PASSWORD = os.environ.get("PERF_PASSWORD", "Demo1234")


def _stack_up(client: httpx.Client) -> bool:
    try:
        r = client.get(f"{BASE}/health", timeout=4)
        return r.status_code == 200
    except Exception:
        return False


def require_stack(client: httpx.Client) -> None:
    if not _stack_up(client):
        if os.environ.get("NOVA_PERF_REQUIRED") == "1":
            pytest.fail(f"NOVA_PERF_REQUIRED=1 但压测栈不可达：{BASE}/health（fail-closed，防 skip 假绿灯）")
        pytest.skip(f"压测栈不可达：{BASE}/health（pytest -m perf 属 nightly 轨道；NOVA_PERF_REQUIRED=1 可升级为红）")


@pytest.fixture(scope="module")
def client():
    with httpx.Client(timeout=30) as c:
        require_stack(c)
        r = c.post(f"{BASE}/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=10)
        assert r.status_code == 200, f"压测登录失败：{r.status_code} {r.text[:120]}（影子租户/演示账号未就绪）"
        d = r.json()["data"]
        token = d["access_token"]
        tid = str(d["tenants"][0]["id"])
        c.headers.update({"Authorization": f"Bearer {token}", "X-Tenant-Id": tid})
        c.perf_tenant_id = tid  # type: ignore[attr-defined]
        # AI 面专项前置：幂等开启所需租户级开关（ffs/set 走租户管理员，失败不阻断读面专项）
        for key in ("ff_tools", "ff_nl2sql", "ff_rag", "ff_bid"):
            try:
                c.post(f"{BASE}/flags/set", json={"flag_key": key, "enabled": True}, timeout=10)
            except Exception:  # noqa: S110
                pass
        yield c
