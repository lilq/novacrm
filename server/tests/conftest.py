"""pytest 公共夹具：server/ 为包根 + 测试专用密钥（真实密钥不入仓，测试值仅内存使用）。"""

import asyncio
import os
import sys
from pathlib import Path

# Windows 默认 ProactorEventLoop 与 psycopg async 不兼容（InterfaceError），
# 会让需要活库的用例在开发机/Windows CI 上假红；统一改用 Selector 事件循环。
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

SERVER_ROOT = Path(__file__).resolve().parent.parent
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

# 单测需要三列制加密与 JWT 可用：在 infra.config 被首次实例化前注入测试密钥。
# 注意：get_settings 有 lru_cache，必须早于任何 infra 导入（本文件最先被加载）。
os.environ.setdefault("NOVA_FIELD_ENCRYPTION_KEY", "dGVzdC1vbmx5LTMyLWJ5dGVzLWFhYmJjY2RkZGVlZmc=")  # 32B base64
os.environ.setdefault("NOVA_JWT_SECRET", "test-only-jwt-secret-for-unit-tests-0123456789abcdef")  # ≥32B
os.environ.setdefault("NOVA_ENV", "dev")
# 单测不依赖外部 valkey：指到必然拒连的端口，验证「缓存不可用→降级继续」路径且测试不卡网
os.environ.setdefault("NOVA_VALKEY_URL", "redis://127.0.0.1:1/0")


# ── A-07/A-08 共享夹具：活数据库（db 标记用例；连不上即 ERROR 红，不做静默 skip）──
import pytest_asyncio


@pytest_asyncio.fixture()
async def db_ready():
    from infra.db import dispose_engine, get_engine

    engine = get_engine()
    async with engine.connect() as conn:
        await conn.execute(__import__("sqlalchemy").text("SELECT 1"))
    yield engine
    await dispose_engine()
