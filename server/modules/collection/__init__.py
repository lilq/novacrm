"""采集管道（C-R09；四表三入口——confidence 由代码计算、污点降级、来源可溯）。"""
from .service import (CollectionError, CONF_THRESHOLD, DEFAULT_MAX_SOURCES, INDUSTRY_PACK_MAX,
                      begin_fetch, compute_confidence, create_source, finish_fetch, ingest_items,
                      list_fetch_logs, list_review_queue, review_item)

__all__ = ["CollectionError", "CONF_THRESHOLD", "DEFAULT_MAX_SOURCES", "INDUSTRY_PACK_MAX",
           "begin_fetch", "compute_confidence", "create_source", "finish_fetch", "ingest_items",
           "list_fetch_logs", "list_review_queue", "review_item"]
