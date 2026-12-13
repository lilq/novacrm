"""CC15 端点测速：小请求测 TTFT/延迟（只作运营参考，不自动改路由）。

走 `infra.llm_gateway.chat_completion(endpoint_id=...)`——治理（密级/止血/熔断/记账）
与生产一致；失败返回 ok=false，不抛给调用方（测速失败不是网关故障）。
"""
from __future__ import annotations

import time


async def speed_test(endpoint_id: str, *, tenant_id: int = 0) -> dict:
    from infra.model_call import call_model

    started = time.monotonic()
    try:
        res = await call_model(
            tenant_id=tenant_id, endpoint_id=endpoint_id, system="ping",
            user_content="ping", max_tokens=8, temperature=0.0, agent_id="a9_ops")
        return {"ok": True, "endpoint_id": endpoint_id,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "first_token_ms": getattr(res, "first_token_ms", None),
                "model": getattr(res, "model", None),
                "tokens_in": getattr(res, "tokens_in", 0),
                "tokens_out": getattr(res, "tokens_out", 0),
                "note": "测速结果只作运营参考，不自动改路由"}
    except Exception as exc:  # noqa: BLE001 —— 测速失败显式返回，不伪装成功
        return {"ok": False, "endpoint_id": endpoint_id,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "error": str(exc)[:200]}


__all__ = ["speed_test"]
