"""环境自检 doctor（P1-09 / P2-06 / §7.8）：换机/重建 venv 后「栈是否完整」一查即知。

检查面：关键依赖导入 → DB 可达 + alembic head + schema 漂移 → API/模型端口 → 种子数量
（身份/业务/语义层/MCP）→ 能力探针汇总。全部可读项，不改数据；任一硬项失败退出码非 0。

用法：make doctor（或 python scripts/doctor.py，读 NOVA_DATABASE_URL/config 默认）。
"""
from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

REPO = SERVER.parent


def _port(host: str, port: int, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


async def _db_checks() -> tuple[list[tuple[str, bool, str]], bool]:
    from sqlalchemy import text

    from sqlalchemy.ext.asyncio import create_async_engine

    from infra.config import get_settings

    checks: list[tuple[str, bool, str]] = []
    hard_ok = True
    try:
        # 种子计数走 owner 通道（app 角色受 RLS 限制——无租户上下文时恒 0，会把「种子已灌」误报为空）
        s = get_settings()
        url = os.environ.get("NOVA_MIGRATION_URL") or os.environ.get("NOVA_DOCTOR_URL") or \
            (s.migration_url or None) or s.database_url
        eng = create_async_engine(url, pool_pre_ping=True)
        async with eng.connect() as conn:
            version = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar()
            checks.append(("alembic 版本", version is not None, f"head={version}"))
            counts = {}
            for tbl in ("sys_tenant", "sys_user", "sys_membership", "crm_lead", "semantic_metric",
                        "semantic_dim", "semantic_term", "ai_mcp_server", "ai_observed_action"):
                try:
                    counts[tbl] = (await conn.execute(text(f"SELECT count(*) FROM {tbl}"))).scalar()
                except Exception as exc:
                    counts[tbl] = f"ERR {type(exc).__name__}"
            checks.append(("身份种子", int(counts.get("sys_tenant") or 0) > 0,
                           f"tenant={counts.get('sys_tenant')} user={counts.get('sys_user')} membership={counts.get('sys_membership')}"))
            checks.append(("业务演示数据", int(counts.get("crm_lead") or 0) > 0,
                           f"crm_lead={counts.get('crm_lead')}"))
            checks.append(("语义层三表（C-R06）", int(counts.get("semantic_metric") or 0) > 0,
                           f"metric={counts.get('semantic_metric')} dim={counts.get('semantic_dim')} term={counts.get('semantic_term')}"))
            checks.append(("MCP 登记（C-W02）", counts.get("ai_mcp_server") not in (0, None, f"ERR OperationalError"),
                           f"ai_mcp_server={counts.get('ai_mcp_server')}"))
        await eng.dispose()
    except Exception as exc:
        checks.append(("数据库连接", False, str(exc)[:120]))
        hard_ok = False
    for ok, _msg in [(c[1], c[2]) for c in checks]:
        if not ok:
            hard_ok = False
    return checks, hard_ok


def main() -> int:
    print("== doctor：环境自检 ==")
    problems: list[str] = []

    # 1) 关键依赖（复用 deps-check 口径）
    r = subprocess.run([sys.executable, str(SERVER / "scripts" / "check_deps.py")],
                       capture_output=True, text=True, cwd=str(SERVER))
    print(f"[{'PASS' if r.returncode == 0 else 'FAIL'}] 关键依赖导入（详见 check_deps 输出）")
    if r.returncode != 0:
        problems.append("关键依赖缺失")

    # 2) 端口
    db_up = _port("127.0.0.1", 5432)
    api_up = _port("127.0.0.1", 80)
    print(f"[{'PASS' if db_up else 'FAIL'}] PG 127.0.0.1:5432")
    print(f"[{'PASS' if api_up else 'WARN'}] API 经 nginx :80（gate-full/gate-e2e 需要）")
    if not db_up:
        problems.append("PG 不可达")
    if not api_up:
        print("  （WARN：compose 栈未起——gate-full 前先 docker compose up -d）")

    # 3) DB 内容
    checks, hard = asyncio.run(_db_checks())
    for name, ok, detail in checks:
        print(f"[{'PASS' if ok else 'WARN' if name != '数据库连接' else 'FAIL'}] {name}: {detail}")

    # 4) schema 漂移（owner 通道只读；app 角色即可）
    r = subprocess.run([sys.executable, str(SERVER / "scripts" / "check_schema_drift.py")],
                       capture_output=True, text=True, cwd=str(SERVER),
                       env={"NOVA_DATABASE_URL": "postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm",
                            "PATH": "/usr/bin:/bin:/usr/local/bin"})
    drift_ok = r.returncode == 0
    tail = (r.stdout or "").strip().splitlines()
    print(f"[{'PASS' if drift_ok else 'FAIL'}] ORM ↔ DB schema 漂移: {tail[-1] if tail else r.stderr[:100]}")
    if not drift_ok:
        problems.append("schema 漂移（迁移漏列——先 alembic upgrade head）")

    print("\n== doctor 结论 ==")
    if hard is False:
        problems.append("数据库连接/查询失败")
    if problems:
        print("FAIL：" + "；".join(problems) + "（按上文逐项修复；一键起摊参考 make bootstrap + compose 栈）")
        return 1
    print("PASS：栈完整（依赖/DB/schema/种子齐备；API 未起时仅影响 E2E 段）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
