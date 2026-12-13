"""Alembic 环境（TECH §1.2：SQLAlchemy 2 + Alembic；迁移从空库可重放是 I0 验收项）。"""

from __future__ import annotations

import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# server/ 为包根
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from infra.config import get_settings  # noqa: E402
from infra.db import Base  # noqa: E402
import infra.credentials  # noqa: E402,F401  HM8 凭证存表 sys_credential
import modules.identity.models  # noqa: E402,F401
import modules.crm.models  # noqa: E402,F401
import modules.crm.influence_models  # noqa: E402,F401  # 联系人影响力派生
import modules.report.models  # noqa: E402,F401  # 报告制品/版本/发布尝试
import modules.review.models  # noqa: E402,F401  # 批量复核
import modules.insights.governance_models  # noqa: E402,F401  # provenance / 改判台账
import modules.agent_manifest.models  # noqa: E402,F401  # 租户 Agent 入职文档
import ai.ledger  # noqa: E402,F401  # AI 记账表（2026-11-22 从 modules/ai_support 迁入 ai/ 域）
import ai.evolution.drafts  # noqa: E402,F401  # EV7/CC17 技能草案（ai_skill_draft）
import infra.outbox  # noqa: E402,F401  # 事务性 outbox domain_events
import rules.models  # noqa: E402,F401  # rule_job_log

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 迁移走 owner 角色（TECH 〔T3〕：迁移用 owner；运行时应用角色 novacrm_app 无 DDL 权限）
import os as _os

config.set_main_option("sqlalchemy.url", _os.environ.get("NOVA_MIGRATION_URL") or get_settings().database_url)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=config.get_main_option("sqlalchemy.url"), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
