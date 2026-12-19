"""CC12 技能包加载/准入（loader）：安装包内容模式 → 租户技能准入。"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from ai.packages.service import installed_patterns, skill_matches


async def skill_entitled(session: AsyncSession, tenant_id: int, skill_id: str,
                         *, require_package: bool = False) -> bool:
    """技能是否在租户已安装包的准入范围。

    - 默认（require_package=False）：无安装 = 不启用包准入（保持内置技能），有安装则需命中包内容；
    - require_package=True（`ff_package_only`）：无安装 = 全拒（仅允许平台批准包），有安装需命中。
    """
    patterns = await installed_patterns(session, tenant_id)
    if not patterns:
        return not require_package
    return skill_matches(patterns, skill_id)


async def package_only_enabled(tenant_id: int) -> bool:
    """CC12 `ff_package_only`：企业租户「仅允许平台批准包」（禁止租户自建/覆写技能）。"""
    try:
        from api.routes.flags import is_flag_on

        return await is_flag_on(tenant_id, "ff_package_only")
    except Exception:  # noqa: BLE001 —— 开关读取失败按 off（不改变既有行为）
        return False


async def enforce_package_only(session: AsyncSession, tenant_id: int, skill_id: str) -> None:
    """package-only 租户的技能必须命中已安装包准入；否则 fail-closed（SKILL.NOT_ENTITLED）。"""
    if not await package_only_enabled(tenant_id):
        return
    if await skill_entitled(session, tenant_id, skill_id, require_package=True):
        return
    from ai.skill_registry import SkillNotAvailable

    raise SkillNotAvailable(
        "SKILL.NOT_ENTITLED",
        f"技能 {skill_id} 不在已安装技能包范围（ff_package_only：仅允许平台批准包）")


async def enforce_overlay_policy(tenant_id: int) -> None:
    """package-only 租户禁止提交自建/覆写 overlay。"""
    if not await package_only_enabled(tenant_id):
        return
    from ai.skill_registry import SkillRegistryError

    raise SkillRegistryError(
        "SKILL.PACKAGE_ONLY",
        "该租户已启用「仅允许平台批准包」（ff_package_only），禁止租户自建/覆写技能")


__all__ = ["skill_entitled", "package_only_enabled", "enforce_package_only",
           "enforce_overlay_policy"]
