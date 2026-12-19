"""CC4 统一上下文装配器（入口别名）。

实现在 `infra/context_assembler.py`：`modules/` 禁止 import `ai/`（架构机检），
而 KB/报告/洞察的 prompt 装配必须走同一套分区/nonce/L4/预算逻辑，因此纯函数下沉 infra。
本模块保持既有导入路径不变（`from ai.context.assembler import assemble`）。
"""
from __future__ import annotations

from infra.context_assembler import (
    DYNAMIC_BOUNDARY,
    L4_DATA_CLASS,
    STABLE_ZONES,
    ZONES,
    AssembledPrompt,
    CacError,
    CacItem,
    _new_nonce,
    assemble,
    sanitize_text,
    write_manifest,
)

__all__ = ["ZONES", "STABLE_ZONES", "DYNAMIC_BOUNDARY", "L4_DATA_CLASS", "CacError", "CacItem",
           "AssembledPrompt", "sanitize_text", "assemble", "write_manifest", "_new_nonce"]
