"""doc-convert 客户端（I6；TECH §1.2bis〔T101〕契约的唯一调用面）。

convert_to_pdf(in_bytes, suffix, fonts_required=[...]) → PDF bytes；
fonts_missing / CONVERT.* 错误契约原样透传（不吞——版式漂移的标书等于废标，属交付级风险）。
服务端仅内网（NOVA_DOC_CONVERT_URL，默认 doc-convert:8092），不接受外部 URL 输入。
"""
from __future__ import annotations

import base64
import os

import httpx


class DocConvertError(Exception):
    def __init__(self, code: str, msg: str) -> None:
        super().__init__(msg)
        self.code, self.msg = code, msg


def convert_to_pdf(data: bytes, suffix: str, *, fonts_required: list[str] | None = None,
                   timeout: int = 90) -> bytes:
    url = os.environ.get("NOVA_DOC_CONVERT_URL", "http://doc-convert:8092")
    try:
        resp = httpx.post(
            f"{url.rstrip('/')}/convert",
            files={"file": (f"in{suffix}", data)},
            data={"out_mime": "application/pdf",
                  "fonts_required": ",".join(fonts_required or [])},
            timeout=timeout)
    except (httpx.ConnectError, httpx.TimeoutException) as exc:
        raise DocConvertError("CONVERT.SERVICE_DOWN", f"doc-convert 不可达：{exc}") from exc
    if resp.status_code == 422:
        detail = resp.json().get("detail", {})
        raise DocConvertError(detail.get("code", "CONVERT.FAILED"),
                              "; ".join(detail.get("errors", [])) or "转换失败")
    if resp.status_code != 200:
        raise DocConvertError("CONVERT.FAILED", f"HTTP {resp.status_code}: {resp.text[:120]}")
    payload = resp.json()
    return base64.b64decode(payload["data_b64"])
