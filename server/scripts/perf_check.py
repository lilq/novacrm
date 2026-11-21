"""P95 性能验收（BUILD_ITERATIONS §3 I0）：列表 P95<500ms / 详情 P95<800ms（种子 1 万条）。

在 api 容器内跑（本机 docker exec novacrm-api python scripts/perf_check.py）。
WS 建连 <2s 由前端/脚本另行抽测（nginx 反代路径）。
"""

from __future__ import annotations

import asyncio
import statistics
import sys
import time

import httpx

BASE = "http://127.0.0.1:8000/api/v1"
EMAIL, PASSWORD = "demo@nova.cn", "Demo1234"


async def main() -> int:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(f"{BASE}/auth/login", json={"email": EMAIL, "password": PASSWORD})
        token = r.json()["data"]["access_token"]
        tenant_id = r.json()["data"]["tenants"][0]["id"]
        headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant_id)}

        # 详情数据源
        r = await client.get(f"{BASE}/leads?page_size=1&page=5000", headers=headers)
        lead_ids = [
            (await client.get(f"{BASE}/leads?page={p}&page_size=1", headers=headers)).json()["data"][0]["id"]
            for p in (10, 100, 1000, 5000, 9999)
        ]

        # 列表压测（60 次）
        list_times = []
        for _ in range(60):
            t0 = time.perf_counter()
            r = await client.get(f"{BASE}/leads?page_size=50", headers=headers)
            assert r.status_code == 200
            list_times.append((time.perf_counter() - t0) * 1000)

        # 详情压测（60 次，散布全表）
        detail_times = []
        for i in range(60):
            lid = lead_ids[i % len(lead_ids)]
            t0 = time.perf_counter()
            r = await client.get(f"{BASE}/leads/{lid}", headers=headers)
            assert r.status_code == 200
            detail_times.append((time.perf_counter() - t0) * 1000)

        def p95(xs):
            return statistics.quantiles(xs, n=20)[18]

        print(f"列表  P50={statistics.median(list_times):.0f}ms  P95={p95(list_times):.0f}ms  目标 <500ms")
        print(f"详情  P50={statistics.median(detail_times):.0f}ms  P95={p95(detail_times):.0f}ms  目标 <800ms")
        ok = p95(list_times) < 500 and p95(detail_times) < 800
        print("性能验收:", "PASS" if ok else "FAIL")
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
