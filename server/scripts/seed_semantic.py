"""语义层 seed（B-R07）：9 视图列口径 → semantic_metric（published，creator=system）。

口径来源 = modules/nl2sql/catalog.py 的 VIEWS（代码常量是语义层的**前身**——一次迁移入表，
此后口径变更走语义层 REST（maker-checker），代码常量保持为 fallback（AI_KB §10 一致性）。
用法：docker exec novacrm-api python scripts/seed_semantic.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from infra.db import bind_tenant, get_session_factory, get_engine, dispose_engine
from infra.snowflake import new_id
from modules.nl2sql.catalog import VIEWS
from modules.semantic.models import SemanticMetric


async def main() -> int:
    factory = get_session_factory()
    eng = get_engine()
    # 平台级 seed（tenant_id IS NULL 不在 RLS 限定——semantic_* 有 tenant_id 列,用系统会话逐租户?）
    # 口径：内置报表指标是**平台级资产**(所有租户同口径)——落 tenant_id=0 的全局行,只读查询时
    # 各租户 UNION 平台行。v1 简化：只 seed 租户 0（问数冲突检查按租户→回退平台行）。
    from sqlalchemy import text

    async with factory() as session:
        await bind_tenant(session, 0)
        n = 0
        for view, (desc, cols) in VIEWS.items():
            for col, label in cols.items():
                exists = (await session.execute(
                    select(SemanticMetric.id).where(
                        SemanticMetric.tenant_id == 0, SemanticMetric.view_name == view,
                        SemanticMetric.column_name == col, SemanticMetric.status == 1))).first()
                if exists:
                    continue
                session.add(SemanticMetric(
                    id=new_id(), tenant_id=0, name=label, view_name=view, column_name=col,
                    description=f"{desc} · {label}", status=1,
                    creator_id=0, creator_name="system-seed"))
                n += 1
        await session.commit()
        print(f"seed 完成：新增 {n} 条指标口径（共 {len(VIEWS)} 视图）")
    await dispose_engine()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
