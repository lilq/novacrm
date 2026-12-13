"""扇出并行效率专项（PERF_DESIGN §10 fanout；并行度 = 串行和 ÷ 墙钟，<0.6 判失败）。

度量对象：copilot 受理（POST /ai/copilot/chat 202——多 Agent 编排/触发器扇出的入口）。
真实编排是否并行在这里可见：受理是异步的，因此比对的是「受理端到端返回」的墙钟；
同时核验 N 并发下 agent_runs 记账仍在（后续核对经 /ai/runs）。

阈值 0.6 迁移自课程 fanout.py（并行度 <0.6 = 扇出实际上在串行）。
"""

import asyncio
import os
import time

import httpx
import pytest

pytestmark = pytest.mark.perf

# 无包上下文（tests/ 无 __init__.py）：BASE 本地声明，夹具在 conftest.py（同目录自动加载）
BASE = os.environ.get("NOVA_PERF_BASE", "http://127.0.0.1/api/v1")

N = int(os.environ.get("NOVA_PERF_FANOUT_N", "4"))  # 受理为写限流域（SECURITY §4.2 每成员 60/min）——并发数与重跑频率都受预算约束


def _headers(client) -> dict:
    return dict(client.headers)


def _accept_once(client, payload) -> tuple[float, int]:
    t0 = time.perf_counter()
    r = client.post(f"{BASE}/ai/copilot/chat", headers=_headers(client), json=payload, timeout=30)
    return time.perf_counter() - t0, r.status_code


def test_fanout_parallel_ratio(client):
    payload = {"text": "扇出专项：用一句话说明什么是线索分配", "context": {"page": "P05"}}
    # 预热：建连/TLS/首请求开销不计入基线（否则毫秒级受理会被客户端开销主导）
    warm_code = _accept_once(client, payload)[1]
    assert warm_code in (202, 429), f"受理失败 {warm_code}（扇出专项前置）"
    # 串行基线（2 次）；429 = 限流如实拒绝（写预算耗尽，非沉默错误）
    serial = []
    for _ in range(2):
        dt, code = _accept_once(client, payload)
        assert code in (202, 429), f"受理失败 {code}（扇出专项前置）"
        serial.append(dt)
    serial_sum = sum(serial)

    # 并发墙钟（N 路）
    async def fanout() -> tuple[float, list[int]]:
        async with httpx.AsyncClient(timeout=30) as ac:
            async def one():
                r = await ac.post(f"{BASE}/ai/copilot/chat", headers=_headers(client), json=payload)
                return r.status_code

            await asyncio.gather(*[one() for _ in range(2)])  # 预热连接池（不计时）
            t0 = time.perf_counter()
            codes = await asyncio.gather(*[one() for _ in range(N)])
            wall = time.perf_counter() - t0
            return wall, codes

    wall, codes = asyncio.run(fanout())
    ok = [c for c in codes if c == 202]
    throttled = [c for c in codes if c == 429]
    if len(ok) < 2:
        reason = f"受理预算不足：202×{len(ok)} 429×{len(throttled)}（写限流 60/min——降 N 或等窗口，PERF_DESIGN §5.2）"
        if os.environ.get("NOVA_PERF_REQUIRED") == "1":
            pytest.fail(reason)
        pytest.skip(reason)  # nightly 之外：限流窗口属环境预算，不当功能回归
    # 受理过快时（毫秒级）比值由事件循环/客户端噪声主导，指标不可判——按环境跳过而非误报回归
    if serial_sum < 0.03 or wall < 0.01:
        pytest.skip(f"受理耗时过低（serial_sum={serial_sum:.3f}s wall={wall:.3f}s），扇出比不可判")
    ratio = serial_sum / wall if wall > 0 else 0.0
    # 受理是轻量入口（真编排在后端异步），扇出比低于 0.6 = 受理面在串行排队
    assert ratio >= 0.6, f"扇出并行度 {ratio:.2f} < 0.6（serial_sum={serial_sum:.2f}s wall={wall:.2f}s）——受理面串行化"
    print(f"fanout: ratio={ratio:.2f}（serial_sum={serial_sum:.2f}s wall={wall:.2f}s n={N} ok={len(ok)} throttled={len(throttled)}）")
