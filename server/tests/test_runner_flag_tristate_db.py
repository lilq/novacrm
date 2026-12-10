"""阶段 3.4：runner 三态开关读取（`is_flag_value`）——value 优先于 enabled、租户行优先。

为什么必须单独覆盖：api/worker 启动时注入的是 `is_flag_value` 而非 `is_flag_on`。
若被改回 `is_flag_on` 的「平台级 ∪ 租户级任一开即 on」布尔合并：
  1) shadow 永远读不到（三态被压平成 on/off）；
  2) 平台默认 on 后租户无法显式回退 off（灰度转默认的回滚路径断裂）。
本用例锁住这两条语义。
"""
from __future__ import annotations

import pytest
from sqlalchemy import text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]

KEY = "ff_runner_pydantic"
TENANT = 934200


async def _cleanup() -> None:
    from infra.db import tenant_session

    async with tenant_session(TENANT) as s:
        await s.execute(text("DELETE FROM sys_feature_flag WHERE flag_key = :k AND tenant_id = :t"),
                        {"k": KEY, "t": TENANT})
        await s.commit()


async def test_flag_value_prefers_value_column_over_enabled(db_ready):
    """value='shadow' 且 enabled=False 时必须返回 'shadow'（enabled 不能压平三态）。"""
    from infra.db import tenant_session
    from modules.identity.service import is_flag_value
    from modules.identity.models import SysFeatureFlag
    from infra.snowflake import new_id

    await _cleanup()
    async with tenant_session(TENANT) as s:
        s.add(SysFeatureFlag(id=new_id(), tenant_id=TENANT, flag_key=KEY,
                             enabled=False, value="shadow"))
        await s.commit()

    assert await is_flag_value(TENANT, KEY) == "shadow"
    await _cleanup()


async def test_flag_value_falls_back_to_enabled_when_value_absent(db_ready):
    """未写 value 的旧行仍按布尔语义生效（向后兼容既有开关）。"""
    from infra.db import tenant_session
    from modules.identity.service import is_flag_value
    from modules.identity.models import SysFeatureFlag
    from infra.snowflake import new_id

    await _cleanup()
    async with tenant_session(TENANT) as s:
        s.add(SysFeatureFlag(id=new_id(), tenant_id=TENANT, flag_key=KEY,
                             enabled=True, value=None))
        await s.commit()

    assert await is_flag_value(TENANT, KEY) is True
    await _cleanup()


async def test_flag_value_none_when_unset(db_ready):
    """无租户行/平台行时返回 None —— 交给 NOVA_RUNNER_BACKEND 环境默认，而不是硬判 off。"""
    from modules.identity.service import is_flag_value

    await _cleanup()
    assert await is_flag_value(TENANT, "ff_never_configured_probe") is None


async def test_resolve_backend_maps_three_states():
    """读取值 → run_skill 后端三态（纯函数，防字符串口径漂移）。"""
    from ai.runners.dispatch import resolve_backend

    assert resolve_backend("off") == "off"
    assert resolve_backend("shadow") == "shadow"
    assert resolve_backend("on") == "on"
    assert resolve_backend(True) == "on"
    assert resolve_backend(False) == "off"
    assert resolve_backend(None, "shadow") == "shadow"
    assert resolve_backend("bogus", "off") == "off"
