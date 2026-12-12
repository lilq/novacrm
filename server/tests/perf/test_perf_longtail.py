"""长尾分支专项（PERF_DESIGN §10 longtail）：低频分支的 P99 与正确性。

低频分支（撞单仲裁/跨租户/合并/审计举证类）在常规压测下零覆盖，但其故障形态
（权限链深、事务长）恰是最脆的。本专项验证：低频入口**响应语义正确**（403 拒绝权
/ 404 不可区分 / 200 正常）且 P99 有界——不追求并发量，只验证「长尾不烂尾」。
"""

import os
import time

import pytest

pytestmark = pytest.mark.perf

BASE = os.environ.get("NOVA_PERF_BASE", "http://127.0.0.1/api/v1")

P99_BUDGET_S = float(os.environ.get("NOVA_PERF_LONGTAIL_P99", "5"))


def _probe(client, method: str, path: str, ok_codes: set[int], **kw) -> tuple[int, float]:
    t0 = time.perf_counter()
    r = client.request(method, f"{BASE}{path}", timeout=30, **kw)
    dt = time.perf_counter() - t0
    assert r.status_code in ok_codes, f"{method} {path} → {r.status_code}（期望 {ok_codes}；{r.text[:120]}）"
    return r.status_code, dt


def test_longtail_branches_correct_and_bounded(client):
    # BASE 已在模块顶层声明（无包上下文，tests/ 无 __init__.py）
    samples: list[tuple[str, float]] = []
    # 公海池（低频读；403/200 均为正确语义——权限决定）
    _, dt = _probe(client, "GET", "/pool", {200, 403})
    samples.append(("pool", dt))
    # 审计日志（低频读；哈希链面）
    _, dt = _probe(client, "GET", "/audit/logs?page=1&page_size=5", {200, 403})
    samples.append(("audit", dt))
    # AI 记忆面板（低频读；graph/acl 链路；路由 = /ai/memory 列表 + /ai/memory/keys）
    _, dt = _probe(client, "GET", "/ai/memory?page=1&page_size=5", {200, 403})
    samples.append(("memory", dt))
    _, dt = _probe(client, "GET", "/ai/memory/keys", {200, 403})
    samples.append(("memory-keys", dt))
    # 语义层（低频读；SMQ 三表）
    _, dt = _probe(client, "GET", "/ai/semantic", {200, 403})
    samples.append(("semantic", dt))
    # 写路径负向语义（不存在的线索立项 → 404 与不存在不可区分）
    _, dt = _probe(client, "POST", "/leads/999999999/establish", {404, 403},
                   json={"customer_name": "长尾探针"})
    samples.append(("establish-404", dt))

    p99 = sorted(d for _, d in samples)[max(0, int(0.99 * (len(samples) - 1)))]
    assert p99 <= P99_BUDGET_S, f"长尾分支 P99 {p99:.2f}s > {P99_BUDGET_S}s（{samples}）"
    print(f"longtail: {[(n, round(d, 3)) for n, d in samples]} p99={p99:.3f}s")
