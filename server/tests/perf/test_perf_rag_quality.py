"""RAG 检索质量 × 负载专项（PERF_DESIGN §10 rag_quality_perf）。

命题：空载达标、负载不达标是隐性回归——rag-gate（Recall@8≥0.85、引用≥0.95）在
压测负载下是否仍成立。本专项以 perf KB 数据档的黄金查询集（expected_queries →
expected 文档标题锚）在 10 路并发下复测引用命中率，阈值 0.85 对齐 rag-gate。

前置：make perf-seed PERF_TIER=reference（影子租户 KB 已入库且嵌入完成）。
"""

import asyncio
import json
import os

import httpx
import pytest

pytestmark = pytest.mark.perf

BASE = os.environ.get("NOVA_PERF_BASE", "http://127.0.0.1/api/v1")

MIN_CITATION = float(os.environ.get("NOVA_PERF_RAG_MIN", "0.85"))
CONC = int(os.environ.get("NOVA_PERF_RAG_CONC", "10"))

# 黄金查询 → 期望命中的文档标题锚（与 seed_perf.py KB_TEMPLATES/KB_QUERY_MAP 同源，
# 改 seed 一侧必改此处——预检/回放机制保证 golden 一致，本表为检索断言锚）
GOLDEN = [
    ("客户公海的回收规则是什么", "客户公海回收规则"),
    ("商机阶段推进有哪些要求", "商机阶段推进要求"),
    ("投标申请需要哪些权限", "投标申请权限说明"),
    ("合同的签订流程", "合同签订流程"),
    ("线索分配规则", "线索分配规则"),
    ("报价折扣上限", "报价政策"),
    ("回款逾期怎么处理", "回款催收规则"),
]


def test_rag_citation_under_load(client):
    H = dict(client.headers)

    async def run() -> list[tuple[str, str | None, bool]]:
        async with httpx.AsyncClient(timeout=60) as ac:
            results: list[tuple[str, str | None, bool]] = []

            async def ask(q: str, anchor: str):
                r = await ac.post(f"{BASE}/kb/ask", headers=H,
                                  json={"query": q, "mode": "single"})
                if r.status_code == 503:
                    results.append((q, None, False))
                    return
                body = r.json().get("data") or {}
                if body.get("degraded"):
                    # 嵌入后端缺失 → 服务端显式降级；专项目标未达成但「诚实」——
                    # 本专项按 fail-closed 报红（与 rag-gate「rerank 降级即判失败」同口径）
                    results.append((q, None, False))
                    return
                text = json.dumps(body, ensure_ascii=False)
                results.append((q, anchor, anchor in text))

            sem = asyncio.Semaphore(CONC)

            async def bounded(q, anchor):
                async with sem:
                    await ask(q, anchor)

            await asyncio.gather(*[bounded(q, a) for q, a in GOLDEN])
            return results

    results = asyncio.run(run())
    degraded = [q for q, a, _hit in results if a is None]
    assert not degraded, f"KB 检索面降级/不可用：{degraded}（先 make perf-seed 并确认嵌入后端在线，不沉默跳过）"
    rate = sum(hit for _, _, hit in results) / len(results)
    assert rate >= MIN_CITATION, (
        f"负载下引用命中率 {rate:.2f} < {MIN_CITATION}（rag-gate 空载口径在负载下失守——隐性回归）")
    print(f"rag_quality_perf: citation={rate:.2f}（{len(results)} golden 查询 @ {CONC} 并发）")
