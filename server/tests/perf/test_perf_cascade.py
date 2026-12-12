"""级联故障与降级声明专项（PERF_DESIGN §10 cascade）。

度量：AI 面高并发拥塞时，(a) interactive 面（copilot 受理）P95 不塌方——
「interactive 不被 batch 拖垮」的 OPS O10 分级承诺实测；(b) 故障/拥塞下的**降级声明
正确率**：LLM 不可用必须显式 503 LLM.UNAVAILABLE（「沉默的错误」= 200 但内容为空 = 失败），
与四级判定的 faultBoundary（§4.1）同一语义。
"""

import asyncio
import os
import time

import httpx
import pytest

pytestmark = pytest.mark.perf

BASE = os.environ.get("NOVA_PERF_BASE", "http://127.0.0.1/api/v1")

N = int(os.environ.get("NOVA_PERF_CASCADE_N", "12"))


def test_cascade_interactive_not_collapsed(client):
    """AI 面拥塞下：受理 202/503 皆为「诚实响应」；P95 ≤ 3s（〔R55〕首字口径的受理面上界）。"""
    payload_kb = {"query": "客户公海的回收规则是什么", "mode": "single"}
    payload_copilot = {"text": "级联专项：一句话说明商机阶段", "context": {"page": "P05"}}
    H = dict(client.headers)

    async def run() -> dict:
        async with httpx.AsyncClient(timeout=45) as ac:
            codes: list[int] = []
            t_copilot: list[float] = []

            async def kb_load():
                for _ in range(3):
                    await ac.post(f"{BASE}/kb/ask", headers=H, json=payload_kb)

            async def copilot_once():
                t0 = time.perf_counter()
                r = await ac.post(f"{BASE}/ai/copilot/chat", headers=H, json=payload_copilot)
                t_copilot.append(time.perf_counter() - t0)
                codes.append(r.status_code)

            t0 = time.perf_counter()
            await asyncio.gather(*[kb_load() for _ in range(3)], *[copilot_once() for _ in range(N)])
            wall = time.perf_counter() - t0
            return {"codes": codes, "p95": sorted(t_copilot)[int(0.95 * (len(t_copilot) - 1))], "wall": wall}

    out = asyncio.run(run())
    # 「诚实响应」：202（受理成功）或 503（LLM.UNAVAILABLE 显式降级）；200 塞空内容/沉默 4xx= 沉默错误
    # 诚实响应集：202 受理 / 429 写限流（SECURITY §4.2 背压）/ 503 LLM.UNAVAILABLE 显式降级
    silent = [c for c in out["codes"] if c not in (202, 429, 503)]
    assert not silent, f"发现沉默错误形态的响应码 {silent}（拥塞下必须 202 或显式 503 LLM.UNAVAILABLE）"
    assert out["p95"] <= 3.0, f"interactive 受理 P95 {out['p95']:.2f}s > 3s——AI 拥塞拖垮在线面（O10 分级失守）"
    print(f"cascade: codes={out['codes']} p95={out['p95']:.2f}s wall={out['wall']:.2f}s")
