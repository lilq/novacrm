"""W2.0 Go/No-Go 探测：端点是否支持原生 tool_calls（接模型后运行）。

用法（需可达端点与模型）：
  python scripts/probe_tool_calling.py --route-key router.classify --tenant 0
  python scripts/probe_tool_calling.py --endpoint ep_qwen3_8b_local_dev --tenant 0   # 评测/运维脚本可用显式端点

退出码：0=返回原生 tool_calls；2=未返回（端点不支持/prompted-only）；3=调用失败。
注意：dev 端点当前登记 `tool_calling: false`，需先在 model_endpoints.dev.yaml 打开并补
model_routes 的 requires 才能期待原生工具调用（见方案 W2.0/W2.5）。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import infra.llm_gateway as gw

_TOOLS = [{
    "type": "function",
    "function": {
        "name": "lookup_lead",
        "description": "按 id 查询线索",
        "parameters": {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]},
    },
}]


async def _run(route_key: str | None, endpoint: str | None, tenant: int) -> int:
    kwargs = dict(
        tenant_id=tenant, system="你是工具调用器，必须调用 lookup_lead 查询线索 1。",
        user_content="查询线索 1（必须调用工具）", response_json=False,
        tools=_TOOLS, tool_choice="auto", agent_id="a_eval_judge", kind="eval",
    )
    try:
        if endpoint:
            res = await gw.chat_completion(endpoint_id=endpoint, **kwargs)
        else:
            res = await gw.chat_completion(route_key=route_key or "router.classify", **kwargs)
    except Exception as exc:  # noqa: BLE001 — 探测脚本需把失败原因打全
        print(f"PROBE ERROR: {type(exc).__name__}: {exc}")
        return 3
    tcs = getattr(res, "tool_calls", None) or []
    if tcs:
        names = [t.get("function", {}).get("name") for t in tcs]
        print(f"PROBE OK: native tool_calls = {names}")
        return 0
    print("PROBE NO-GO: 端点未返回原生 tool_calls（可能 prompted-only 或不支持）")
    return 2


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--route-key", default="router.classify")
    ap.add_argument("--endpoint", default=None, help="显式端点（评测/运维；生产业务禁用）")
    ap.add_argument("--tenant", type=int, default=0)
    ap.add_argument("--timeout", type=float, default=30.0, help="整体超时秒（端点不可达时快速失败）")
    args = ap.parse_args()
    try:
        return asyncio.run(asyncio.wait_for(_run(args.route_key, args.endpoint, args.tenant),
                                            timeout=args.timeout))
    except asyncio.TimeoutError:
        print(f"PROBE TIMEOUT: {args.timeout}s 内未响应（模型/端点未起？）")
        return 3


if __name__ == "__main__":
    sys.exit(main())
