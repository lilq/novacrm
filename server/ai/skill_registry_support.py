"""技能注册表小工具（文件大小棘轮拆分）：版本号解析与表存在探测。

保持 `ai.skill_registry` 的既有调用点不变（以同名私有别名导入）。
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession


def version_num(version: str) -> int:
    try:
        return int(str(version).lstrip("v"))
    except ValueError:
        return 0


async def table_exists(session: AsyncSession, name: str) -> bool:
    try:
        return bool((await session.execute(text(f"SELECT to_regclass('{name}')"))).scalar())
    except SQLAlchemyError:
        return False


__all__ = ["version_num", "table_exists"]
