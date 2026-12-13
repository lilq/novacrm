"""CC9 会话索引全量重建（幂等；上线回填与索引事故修复用）。

用法：
  cd server && .venv/bin/python scripts/rebuild_session_index.py            # 全部活跃租户
  cd server && .venv/bin/python scripts/rebuild_session_index.py --tenant 123 --limit 2000

口径：索引是 `ai_session_events` 的只读投影——本脚本只读事件、只写 `ai_session_index`，
可重复执行；跨租户逐个 `tenant_session`（FORCE RLS 下未绑定租户查不到任何行）。
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, text


async def rebuild(tenant_id: int | None = None, limit: int = 5000) -> dict:
    from ai.session.index import refresh_session
    from infra.db import get_session_factory, tenant_session
    from modules.identity.models import SysTenant

    if tenant_id is not None:
        tenants = [int(tenant_id)]
    else:
        async with get_session_factory()() as session:
            tenants = [int(t) for t in (await session.execute(
                select(SysTenant.id).where(SysTenant.status != 4))).scalars().all()]
    rebuilt, skipped = 0, 0
    for tid in tenants:
        async with tenant_session(tid) as session:
            pairs = (await session.execute(text(
                "SELECT DISTINCT membership_id, session_id FROM ai_session_events "
                "WHERE tenant_id = :t ORDER BY session_id LIMIT :n"),
                {"t": tid, "n": max(1, limit)})).all()
        for membership_id, session_id in pairs:
            async with tenant_session(tid) as session:
                if await refresh_session(session, tenant_id=tid,
                                         membership_id=int(membership_id),
                                         session_id=str(session_id)):
                    await session.commit()
                    rebuilt += 1
                else:
                    skipped += 1
    return {"tenants": len(tenants), "rebuilt": rebuilt, "skipped": skipped}


def main() -> int:
    parser = argparse.ArgumentParser(description="CC9 会话索引全量重建（幂等）")
    parser.add_argument("--tenant", type=int, default=None, help="只重建指定租户")
    parser.add_argument("--limit", type=int, default=5000, help="每租户最多会话数")
    args = parser.parse_args()
    out = asyncio.run(rebuild(args.tenant, args.limit))
    print(f"rebuild_session_index: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
