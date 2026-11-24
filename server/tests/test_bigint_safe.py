"""bigint-safe 中间件：雪花 ID >2^53 序列化为字符串（TECH §11-3）。"""

import json

from api.bigint_safe import BigintSafeMiddleware


class FakeApp:
    """回放固定 JSON 响应的最小 ASGI app。"""

    def __init__(self, body: bytes) -> None:
        self.body = body

    async def __call__(self, scope, receive, send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": self.body})


async def _run(app_asgi, payload: bytes) -> bytes:
    captured: dict = {}

    async def send(message) -> None:
        if message["type"] == "http.response.body":
            captured["body"] = message.get("body", b"")

    await app_asgi({"type": "http"}, None, send)
    return captured["body"]


def test_bigint_ids_become_strings():
    import asyncio

    raw = json.dumps({"id": 399813374449291264, "small": 42, "nested": {"run_id": 123456789012345678}}).encode()
    wrapped = BigintSafeMiddleware(FakeApp(raw))
    body = asyncio.run(_run(wrapped, raw))
    # 16 位以上数字加引号；小整数不动
    assert b'"399813374449291264"' in body
    assert b'"123456789012345678"' in body
    assert b": 42" in body
    # 加引号后必须仍是合法 JSON
    data = json.loads(body)
    assert data["id"] == "399813374449291264"
    assert data["small"] == 42


def test_bigint_in_arrays_become_strings():
    """数组元素位置同样要转字符串：集团成员管辖范围 scope=[租户 id…] 是整数数组，
    只认「键: 数字」的正则匹配不到（前面是 [ 或 ,），浏览器端会丢精度。"""
    import asyncio

    raw = json.dumps({"scope": [399813374449291264, 7], "ids": [399813374449291264],
                      "names": {"399813374449291264": "甲"}, "note": "单号 399813374449291264"}).encode()
    body = asyncio.run(_run(BigintSafeMiddleware(FakeApp(raw)), raw))
    data = json.loads(body)
    assert data["scope"] == ["399813374449291264", 7]  # 大整数转字符串，小整数不动
    assert data["ids"] == ["399813374449291264"]
    assert data["names"] == {"399813374449291264": "甲"}  # 对象键本来就是字符串，不受影响
    assert data["note"] == "单号 399813374449291264"  # 字符串内部的数字不动
