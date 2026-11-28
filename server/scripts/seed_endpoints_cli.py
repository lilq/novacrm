#!/usr/bin/env python
"""P52 CLI：YAML 注册表 → ai_model_endpoint 表同步（幂等；make bootstrap 调用）。"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402

from infra.db import get_engine  # noqa: E402
from scripts.seed_endpoints import sync_endpoints  # noqa: E402


async def main() -> int:
    engine = get_engine()
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        out = await sync_endpoints(session)
    await engine.dispose()
    print(f"seed_endpoints: 同步 {out['yaml_count']} 条（新建 {out['created']} / 更新 {out['updated']}，表共 {out['table_count']} 行）")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
