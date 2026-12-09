"""W3.5 迁移回滚演练：upgrade head → downgrade -1 → upgrade head。

只验“最近一次迁移可逆”，**不跑 downgrade base**（多个迁移的 downgrade 是有意 no-op）。
需 NOVA_MIGRATION_URL（owner）。运行：
  cd server && NOVA_MIGRATION_URL=postgresql+psycopg://novacrm_owner:...@127.0.0.1:5432/novacrm \
    python scripts/migration_roundtrip.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent


def _alembic(*args: str) -> int:
    cmd = ["alembic", "-c", "migrations/alembic.ini", *args]
    print("+ " + " ".join(cmd))
    return subprocess.run(cmd, cwd=SERVER).returncode


def main() -> int:
    if _alembic("upgrade", "head") != 0:
        return 1
    if _alembic("downgrade", "-1") != 0:
        print("降级失败：最近一次迁移不可逆（或需白名单例外）")
        return 1
    if _alembic("upgrade", "head") != 0:
        return 1
    print("migration_roundtrip: PASS（head -> -1 -> head）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
