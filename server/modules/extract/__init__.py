"""文档结构化抽取（C-R05；合同/发票/资质业绩/导入列映射——校验位与算术由代码做）。"""
from .extract import SCHEMAS, map_columns, run_extract, verify_fields

__all__ = ["SCHEMAS", "map_columns", "run_extract", "verify_fields"]
