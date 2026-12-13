"""ORM ↔ DB schema 漂移机检（阶段 C/D 核查 §7.1：长闸）。

背景：2026-11-27 核查发现 4 张表漂移（ai_plan/approval_flow/llm_calls/sys_tenant_relation）——
「ORM 已改、迁移没改」在 alembic head 下静默存活，直到接口 500 才暴露。

机制：读取 Base.metadata 全部表，与当前库 information_schema 逐表比对列集合；
缺列（ORM 有 DB 无）→ 退出码 1（门禁红）；多列（DB 有 ORM 无）→ 告警不阻断（手工补列/回填过渡态）。
同时比对列默认值不一致（第二评审 §11#5：只比列名会漏语义漂移，如 actor_type 默认 1≠2）。

用法：
    python scripts/check_schema_drift.py            # 用 NOVA_DATABASE_URL / config 默认
    python scripts/check_schema_drift.py --json     # 输出 JSON（供 CI 消费）
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402


async def _db_columns(conn) -> dict[str, dict[str, dict]]:
    """table -> column -> {nullable, server_default}（全部 schema=public）。"""
    rows = await conn.execute(text(
        "SELECT table_name, column_name, is_nullable, column_default "
        "FROM information_schema.columns WHERE table_schema = 'public'"))
    out: dict[str, dict[str, dict]] = {}
    for tbl, col, nullable, default in rows:
        out.setdefault(tbl, {})[col] = {"nullable": nullable == "YES", "default": default}
    return out


def _orm_default(col) -> str | None:
    """ORM server_default 归一为 information_schema.column_default 的可比对片段（尽力而为）。"""
    sd = col.server_default
    if sd is None:
        return None
    arg = getattr(sd, "arg", None)
    if arg is None:
        return None
    if hasattr(arg, "text"):
        return arg.text
    return str(arg)


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = ap.parse_args()

    from infra.db import Base, get_engine
    from sqlalchemy.ext.asyncio import AsyncSession  # noqa: F401  确认 async 栈可用

    # import 副作用：注册全部 ORM 模型——动态发现全部 models.py（新增模块表自动纳入机检面）
    import importlib  # noqa: F401

    repo = Path(__file__).resolve().parent.parent
    model_mods = sorted(
        p.relative_to(repo).with_suffix("").as_posix().replace("/", ".")
        for p in list(repo.glob("modules/*/models.py")) + [repo / "ai" / "ledger.py",
                                                          repo / "infra" / "outbox.py",
                                                          repo / "ai" / "evolution" / "drafts.py"]
    )
    for mod in model_mods:
        importlib.import_module(mod)

    missing: dict[str, list[str]] = {}
    extra: dict[str, list[str]] = {}
    default_drift: list[str] = []

    engine = get_engine()
    async with engine.connect() as conn:
        db = await _db_columns(conn)
    await engine.dispose()

    for tbl, table in sorted(Base.metadata.tables.items()):
        db_cols = db.get(tbl)
        if db_cols is None:
            missing.setdefault(tbl, ["<整表缺失>"])
            continue
        orm_names = {c.name for c in table.columns}
        db_names = set(db_cols)
        miss = sorted(orm_names - db_names)
        if miss:
            missing[tbl] = miss
        ext = sorted(db_names - orm_names)
        if ext:
            extra[tbl] = ext
        # 默认值漂移（只对两侧都有的列；server_default 两侧任一声明才比）
        for c in table.columns:
            if c.name not in db_cols:
                continue
            orm_def = _orm_default(c)
            if orm_def is None or c.name == "id":
                continue
            db_def = db_cols[c.name]["default"] or ""
            # 归一：剥类型转换与引号差异后前缀匹配（'0'::BIGINT vs 0 / "'{}'::json" vs {} ）
            norm = lambda s: str(s).strip().strip("'").split("::")[0]  # noqa: E731
            if norm(orm_def) not in norm(db_def) and norm(db_def) not in norm(orm_def):
                default_drift.append(f"{tbl}.{c.name}: orm={orm_def!r} db={db_def!r}")

    report = {"missing": missing, "extra": extra, "default_drift": default_drift,
              "tables_checked": len(Base.metadata.tables)}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"schema 漂移机检：检查 {len(Base.metadata.tables)} 张 ORM 表")
        for tbl, cols in missing.items():
            print(f"  MISSING {tbl}: {cols}（ORM 有 DB 无——迁移漏列，接口将 500）")
        for tbl, cols in extra.items():
            print(f"  extra   {tbl}: {cols}（DB 有 ORM 无——多为手工补列/回填过渡，告警不阻断）")
        for d in default_drift:
            print(f"  default {d}")
        if not missing and not default_drift:
            print("  缺列=0，默认值漂移=0 → PASS")

    # 门禁口径：缺列与默认值漂移 = 红；DB 多列 = 告警（不阻断）
    return 1 if (missing or default_drift) else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
