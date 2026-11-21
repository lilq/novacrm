#!/usr/bin/env bash
# 一键重置 demo（OPS 运维底线：一条命令重置 demo 数据）。
# 用法：bash deploy/reset-demo.sh
set -euo pipefail
cd "$(dirname "$0")"

docker compose stop postgres-primary >/dev/null 2>&1 || true
docker compose rm -f postgres-primary >/dev/null 2>&1 || true
docker volume rm novacrm_pgdata >/dev/null 2>&1 || true
docker compose up -d postgres-primary >/dev/null 2>&1
echo "等待 PG 就绪…"
sleep 8
docker compose run --rm api alembic -c migrations/alembic.ini upgrade head
docker exec novacrm-api python scripts/seed.py
docker compose up -d api worker-interactive nginx
echo "重置完成：http://127.0.0.1  登录 demo@nova.cn / Demo1234"
