#!/bin/bash
# I7 备份：允许容器网络内的复制连接（热备 novacrm-postgres-standby 经复制槽流复制）。
# 镜像默认的 pg_hba 只放行本机的 replication 连接；`host all all all` 不匹配物理复制连接。
# 口令认证（scram-sha-256）；网段与 compose 的 internal 网络一致（172.30.0.0/24）。
set -e
grep -q "host replication replicator 172.30.0.0/24" "$PGDATA/pg_hba.conf" || \
  printf "\n# I7 备份：热备的流复制连接（OPS §5）\nhost replication replicator 172.30.0.0/24 scram-sha-256\n" >> "$PGDATA/pg_hba.conf"
