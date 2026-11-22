"""E2E 共享客户端（TOOLS §4 契约：429 指数退避 ≤3 次）。

为什么要这层：nginx 入口粗筛（120r/m burst 40）在整套件连跑时会命中 429；
测试脚本大量使用 `.json()["data"]` 假设成功响应，命中限流时曾经直接 JSONDecodeError 崩掉整个套件。
套件是被测系统真实入口下的消费者，应当遵守与前端相同的退避约定，而不是各自的请求互撞。
"""
from __future__ import annotations

import time

import httpx

MAX_RETRIES = 3  # 与 TOOLS §4「429/超时指数退避 ≤3 次」对齐


class RetryingClient(httpx.Client):
    """httpx.Client 子类：仅对入口粗筛限流（COMMON.RATE_LIMITED）退避重试，最多 3 次。

    业务级 429（KB.RATE_LIMIT / AUTH.RATE_LIMITED）不重试——那是被测行为本身，
    必须原样交给用例断言，否则把「上限契约」测成「永远不撞上限」。
    """

    def send(self, request: httpx.Request, **kw) -> httpx.Response:
        resp = super().send(request, **kw)
        for attempt in range(MAX_RETRIES):
            if resp.status_code != 429 or "COMMON.RATE_LIMITED" not in (resp.text or ""):
                return resp
            retry_after = resp.headers.get("retry-after")
            try:
                wait = float(retry_after) if retry_after else float(2 ** attempt)
            except ValueError:
                wait = float(2 ** attempt)
            time.sleep(min(wait, 30.0))
            request.read()  # 重发前确保 body 已加载（httpx 惰性读取）
            resp = super().send(request, **kw)
        return resp  # 耗尽重试仍 429：交给用例断言，暴露限流问题而非掩盖
