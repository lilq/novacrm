#!/usr/bin/env bash
# 一次性启用流复制与归档所需的数据库对象（幂等，可重复执行）：
#   - 复制角色 replicator（REPLICATION LOGIN）与物理复制槽 standby1（failover 时防止主库回收热备还没收到的 WAL）
# 前置：postgres-primary 已按 archive_mode=on 启动（见 docker-compose.yml）；本脚本只建对象，不改主库参数。
set -euo pipefail
ENV_FILE="${NOVA_ENV_FILE:-$(cd "$(dirname "$0")/../../.." && pwd)/.env}"
# shellcheck disable=SC1090
set -a; [ -f "$ENV_FILE" ] && . "$ENV_FILE"; set +a
[ -n "${NOVA_REPLICATION_PASSWORD:-}" ] || { echo "请在 .env 设置 NOVA_REPLICATION_PASSWORD（热备连接主库的口令）"; exit 2; }
ARCH="$(docker exec novacrm-postgres psql -U novacrm_owner -d postgres -tAc "SHOW archive_mode" | tr -d '[:space:]')"
[ "$ARCH" = "on" ] || { echo "主库 archive_mode=$ARCH：请先按 docker-compose.yml 的 postgres-primary command 重建主库容器"; exit 3; }
# 连接白名单：镜像默认只放行本机的复制连接（全新初始化的库由 initdb/03-replication-hba.sh 追加；存量库在此补）
docker exec novacrm-postgres bash -euo pipefail -c '
  HBA="$PGDATA/pg_hba.conf"
  grep -q "host replication replicator 172.30.0.0/24" "$HBA" || printf "\n# I7 备份：热备的流复制连接（OPS §5）\nhost replication replicator 172.30.0.0/24 scram-sha-256\n" >> "$HBA"
  psql -U novacrm_owner -d postgres -qtA -c "SELECT pg_reload_conf()" >/dev/null'
echo "OK 复制连接白名单就绪"
# 必须带 -i：docker exec 默认不转发标准输入，不带的话 psql 读到空输入、什么也不执行却返回 0（曾因此误报「就绪」）
docker exec -i novacrm-postgres psql -U novacrm_owner -d postgres -v ON_ERROR_STOP=1 -v pw="$NOVA_REPLICATION_PASSWORD" -qtA <<'SQL'
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'replicator') THEN
    CREATE ROLE replicator WITH REPLICATION LOGIN;
  END IF;
END $$;
ALTER ROLE replicator WITH REPLICATION LOGIN PASSWORD :'pw';
SELECT 1 FROM pg_create_physical_replication_slot('standby1', true) WHERE NOT EXISTS (
  SELECT 1 FROM pg_replication_slots WHERE slot_name = 'standby1' AND plugin IS NULL);
SQL
STATE="$(docker exec novacrm-postgres psql -U novacrm_owner -d postgres -qtA -c "SELECT (SELECT rolreplication AND rolcanlogin AND rolpassword IS NOT NULL FROM pg_authid WHERE rolname = 'replicator')::text || '/' || (SELECT count(*) = 1 FROM pg_replication_slots WHERE slot_name = 'standby1' AND plugin IS NULL)::text")"
[ "$STATE" = "true/true" ] || { echo "回读校验失败（角色可复制且有口令 / 复制槽存在）= $STATE"; exit 4; }
echo "OK replicator 角色与复制槽 standby1 就绪（已回读确认；热备经复制槽 standby1 流复制，WAL 由主库 archive_command 持续归档）"
