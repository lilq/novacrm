"""B-W06 收口：agent_memory.valid_from 存量回填（2026-11-28 核查补落点）。

TRACEABILITY.md:214 声明「存量回填 96 行」但仓库无对应脚本/迁移——本脚本即该声明的
可执行落点，幂等可重跑：

- valid_from IS NULL 的行 → 回填 gmt_create_time（事实成立时刻；双时态〔MM4〕口径：
  写入即生效，无未来的 valid_from 语义）。
- owner 通道（跨租户 UPDATE；app 角色受 RLS 限制无租户上下文会恒 0 行——同 doctor.py 口径）。
- 回填后打印行数留痕；0 行 = 已回填完成（幂等）。

用法：NOVA_MIGRATION_URL=... python scripts/backfill_memory_valid_from.py
"""

from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text  # noqa: E402

from infra.db import get_engine  # noqa: E402
from infra.log import get_logger  # noqa: E402

log = get_logger("memory_backfill")


async def main() -> int:
    # 回填走 owner 通道：优先 NOVA_MIGRATION_URL（建表级权限），未配则回退 NOVA_DATABASE_URL
    url = os.environ.get("NOVA_MIGRATION_URL") or os.environ.get("NOVA_DATABASE_URL")
    if not url:
        print("backfill: FAIL —— 未配置 NOVA_MIGRATION_URL / NOVA_DATABASE_URL")
        return 1
    os.environ.setdefault("NOVA_DATABASE_URL", url)
    engine = get_engine()
    async with engine.begin() as conn:
        # 只回填缺口行；gmt_create_time 非空约束保证回填值恒存在（双时态 valid_from = 事实成立时刻）。
        # agent_memory 无软删列（生命周期走 status/superseded_by）——回填面向全部 NULL 行，幂等可重跑
        result = await conn.execute(text(
            "UPDATE agent_memory SET valid_from = gmt_create_time WHERE valid_from IS NULL"))
        remaining = (await conn.execute(text(
            "SELECT count(*) FROM agent_memory WHERE valid_from IS NULL"))).scalar()
    print(f"backfill: PASS —— 回填 valid_from {result.rowcount} 行；剩余 NULL（软删以外）= {remaining}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
