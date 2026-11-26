"""doc-parse 版面感知解析（C-R04；设计 v2.2 §2-10 / §5.5 / §6.1）。

选型（TECH §1.2 登记口径）：PaddleOCR 3.7 线——版面 PP-StructureV3 流水线、识别模型
PaddleOCR-VL-1.6；Qwen3-VL-8B-Instruct（路由键 vision）为扫描件/表格兜底；Docling 备选
未装；MinerU 许可不装〔T108〕。RapidOCR（infra.ocr，CPU ONNX）为**现行保底引擎**。

引擎链（显式降级不静默——ADR-033 口径；engine 字段始终如实标记实际使用的引擎）：
  paddle（NOVA_DOCPARSE_PADDLE=1 且包可用） → vlm（vision 路由端点可用） → rapid/text（保底）

产出 LayoutDoc：blocks（heading/para/table 三类，表格带 table_struct 行列结构，
与 KB chunker 的 block_kind=2 表格原子化语义对齐）+ engine + degraded + notes。
本模块不 import ai/（分层约束）；VLM 经 infra 网关按路由键调用。
"""
from .layout import LayoutBlock, LayoutDoc, parse_layout

__all__ = ["LayoutBlock", "LayoutDoc", "parse_layout"]
