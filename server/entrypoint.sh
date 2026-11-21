#!/bin/sh
# api/worker 容器入口：先迁移（Alembic 与代码分离发布口径；dev 单机一容器内顺序执行）
# 迁移用 owner 角色（NOVA_MIGRATION_URL），运行时用 app 角色（NOVA_DATABASE_URL，无 DDL/BYPASSRLS）。
# 生产发布为独立迁移 job + 双人审批（OPS §1.3），此处仅 dev 简化。
set -e
cd /app
if [ "$NOVA_SKIP_MIGRATE" != "1" ]; then
  alembic -c migrations/alembic.ini upgrade head
fi
exec "$@"
