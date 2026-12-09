"""依赖导入自检（P2-06 / §7.8）：requirements.txt 声明的关键运行时依赖逐个 import。

背景（2026-11-27 核查）：运行 venv 缺 pytest/pydantic-graph/opentelemetry-sdk/mcp 等
已声明依赖——「门禁全绿」依赖人工拼环境，换机/重建 venv 即复现失败。本脚本纳入
make deps-check → gate-full：环境漂移在门禁红，而不是运行时 500。
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

# 关键依赖 → import 名（与 requirements.txt 声明一一对齐——只检声明面，不检未登记包；
# 重库 torch/transformers/sentence-transformers 导入耗时且不涉关键路径，归入 EXTENDED 段默认跳过）
CRITICAL = [
    ("fastapi", "fastapi"),
    ("uvicorn[standard]", "uvicorn"),
    ("sqlalchemy[asyncio]", "sqlalchemy"),
    ("alembic", "alembic"),
    ("psycopg[binary]", "psycopg"),
    ("pydantic", "pydantic"),
    ("pydantic-settings", "pydantic_settings"),
    ("PyJWT", "jwt"),
    ("argon2-cffi", "argon2"),
    ("taskiq", "taskiq"),
    ("taskiq-redis", "taskiq_redis"),
    ("redis（taskiq-redis 携带；cache/queue 客户端）", "redis"),
    ("APScheduler", "apscheduler"),
    ("structlog", "structlog"),
    ("PyYAML", "yaml"),
    ("jsonschema", "jsonschema"),
    ("httpx", "httpx"),
    ("cryptography", "cryptography"),
    ("websockets", "websockets"),
    ("pypdf", "pypdf"),
    ("openpyxl", "openpyxl"),
    ("boto3", "boto3"),
    ("python-docx", "docx"),
    ("sqlglot", "sqlglot"),
    ("pydantic-graph", "pydantic_graph"),          # C-R03 标书管道
    ("pydantic-ai", "pydantic_ai"),                # W2.1 AgentRunner（PydanticAI runner）
    ("mcp", "mcp"),                                # C-W02 MCP 客户端
    ("opentelemetry-sdk", "opentelemetry.sdk"),    # P1-01：观测可缺失运行，但声明了就必须可导入
    ("opentelemetry-exporter-otlp", "opentelemetry.exporter.otlp"),
]

# 可选/重型依赖：CI 精简安装会剔除（torch 链路/OCR/光栅化/图像），缺位不算环境漂移——
# 这些能力相关路径均为懒加载，缺库时功能降级而非门禁红。仅提示，不阻断。
OPTIONAL_HEAVY = [
    ("rapidocr-onnxruntime", "rapidocr_onnxruntime"),
    ("pypdfium2", "pypdfium2"),
    ("pillow", "PIL"),
]


def main() -> int:
    missing: list[str] = []
    for label, mod in CRITICAL:
        try:
            importlib.import_module(mod)
            print(f"  ok      {label}")
        except Exception as exc:
            missing.append(f"{label} ({mod}): {type(exc).__name__}: {str(exc)[:80]}")
            print(f"  MISSING {label} —— {type(exc).__name__}: {str(exc)[:80]}")
    for label, mod in OPTIONAL_HEAVY:
        try:
            importlib.import_module(mod)
            print(f"  ok*     {label}（可选/重型）")
        except Exception as exc:  # noqa: BLE001 —— 可选/重型依赖缺位仅提示，不阻断门禁
            print(f"  SKIP    {label}（可选/重型，CI 精简安装可缺）—— {type(exc).__name__}")
    if missing:
        print(f"\ncheck_deps: FAIL —— {len(missing)} 个关键依赖不可导入（pip install -r server/requirements.txt）")
        return 1
    print("\ncheck_deps: PASS（关键依赖全部可导入）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
