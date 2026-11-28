#!/usr/bin/env python
"""P52 机检：ai_model_endpoint 表 ↔ YAML 注册表对账（字段级）。

fail-closed：表缺失/字段漂移/YAML 已删未标 retired → 退出码 1。
表为空时提示先跑 seed（make bootstrap 已含）。进 make static-checks。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from ai.endpoint_models import AiModelEndpoint  # noqa: E402
from infra.db import get_engine  # noqa: E402
from scripts.seed_endpoints import diff_endpoints  # noqa: E402
from ai.contracts import load_endpoints  # noqa: E402


async def main() -> int:
    from sqlalchemy.ext.asyncio import async_sessionmaker

    engine = get_engine()
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        rows = (await session.execute(select(AiModelEndpoint))).scalars().all()
    await engine.dispose()

    yaml_eps = load_endpoints()
    if not rows:
        print("check_endpoint_sync: FAIL——ai_model_endpoint 表为空，先跑 make bootstrap（seed_endpoints）")
        return 1
    problems = diff_endpoints(rows, yaml_eps)
    if problems:
        print(f"check_endpoint_sync: FAIL——{len(problems)} 处漂移：")
        for p in problems[:20]:
            print(f"  - {p}")
        print("修复：make bootstrap（seed_endpoints 幂等重同步）或回改 YAML")
        return 1
    print(f"check_endpoint_sync: PASS（{len(rows)} 行与 YAML 注册表 {len(yaml_eps)} 条一致）")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
