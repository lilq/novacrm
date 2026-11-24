"""bigint-safe 中间件：雪花 ID（bigint）在 JS 端丢精度（>2^53），全局把大整数序列化为字符串。

口径：TECH §11-3 全表 bigint 雪花 ID 定案的配套——所有 >Number.MAX_SAFE_INTEGER 的整数
在 JSON 输出层转字符串（业界标准做法，避免逐个 DTO 改造）。前端一律按字符串消费 id。

实现为纯 ASGI 中间件：缓冲 JSON 响应体后做一次正则替换（响应体小，缓冲成本可忽略）。
不做流式响应的流内改写——本项目 JSON 响应均为一次性 body。
"""

from __future__ import annotations

import re

from starlette.datastructures import MutableHeaders

# 值位置**与数组元素位置**的 16 位以上纯数字（JSON 里雪花 id 全部 ≥16 位十进制）。
# 此前只认「键: 数字」——数组元素前面是 [ 或 ,，匹配不到：集团成员管辖范围（scope: [租户 id…]）
# 这类整数数组到浏览器会丢精度（编写 P61 页面时发现）。
_BIGINT_RE = re.compile(rb'([\[:,]\s*)(\d{16,})(?=\s*[,\}\]])')


class BigintSafeMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start_message: dict | None = None
        body_parts: list[bytes] = []

        async def send_wrapper(message) -> None:
            nonlocal start_message
            if message["type"] == "http.response.start":
                start_message = message
                return
            body_parts.append(message.get("body", b""))
            if message.get("more_body", False):
                # 流式（WS 之外的 SSE 类）不处理，透传
                await send(start_message)
                await send(message)
                start_message = None
                return
            new_body = _BIGINT_RE.sub(rb'\1"\2"', b"".join(body_parts))
            headers = MutableHeaders(raw=start_message["headers"])
            headers["content-length"] = str(len(new_body))
            await send(start_message)
            await send({"type": "http.response.body", "body": new_body})

        await self.app(scope, receive, send_wrapper)
