#!/usr/bin/env bash
# 每日全量基础备份（I7 备份；OPS §5）：从**热备**拉取 pg_basebackup（不压主库），gzip 后用 AES-256-GCM 加密落盘。
#
# 前置：主库已按 archive_mode=on 启动（compose 的 postgres-primary command），bin/enable-archiving.sh 已执行，
#       热备容器 novacrm-postgres-standby 已启动（docker compose --profile backup up -d postgres-standby）。
# 保留：全量 NOVA_BACKUP_KEEP_DAYS（默认 30）天；归档 WAL 由本脚本顺带清理 NOVA_WAL_KEEP_DAYS（默认 7）天前的段。
# 异地：v1 只落本机备份目录——同步到异地对象存储须配置凭据后另接（见 README「未完成」）。
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="${NOVA_BACKUP_DIR:-$HERE/data}"
KEY_FILE="${NOVA_BACKUP_KEY_FILE:?请设置 NOVA_BACKUP_KEY_FILE（bin/init-key.sh 生成）}"
STANDBY="${NOVA_STANDBY_CONTAINER:-novacrm-postgres-standby}"
KEEP_DAYS="${NOVA_BACKUP_KEEP_DAYS:-30}"
WAL_KEEP_DAYS="${NOVA_WAL_KEEP_DAYS:-7}"
TS="$(date +%Y%m%dT%H%M%S)"
SRC="$STANDBY"
[ -f "$KEY_FILE" ] || { echo "缺少密钥文件：$KEY_FILE"; exit 2; }
mkdir -p "$DATA_DIR/full/$TS" "$DATA_DIR/work" "$DATA_DIR/wal"
if [ "$(docker inspect -f '{{.State.Running}}' "$STANDBY" 2>/dev/null)" != "true" ]; then
  [ "${ALLOW_PRIMARY:-0}" = "1" ] || { echo "热备 $STANDBY 未运行：按设计不从主库拉全量。临时需要请设 ALLOW_PRIMARY=1"; exit 3; }
  SRC="novacrm-postgres"; echo "警告：正在从主库拉取（临时方案，会占用主库 IO）" >&2
fi
# -X none：备份内不带 WAL——时间点恢复完全依赖归档 WAL（否则恢复只能到备份结束时刻）。
# 在热备上执行会提示 “WAL archiving is not enabled”：那是热备自身的 archive_mode=off，归档由主库负责，属预期
docker exec "$SRC" pg_basebackup -h /var/run/postgresql -U novacrm_owner -D "/backup/work/$TS" -X none -F t -z -P >/dev/null
# pg_basebackup 以 0700 创建产物目录（属主为容器内用户）：放开该目录的读权限，宿主机上的脚本才能取走并加密
docker exec "$SRC" chmod -R a+rX "/backup/work/$TS"
[ -s "$DATA_DIR/work/$TS/base.tar.gz" ] || { echo "pg_basebackup 未产出 base.tar.gz"; exit 4; }
python3 "$HERE/bin/crypt.py" enc --key "$KEY_FILE" --in "$DATA_DIR/work/$TS/base.tar.gz" --out "$DATA_DIR/full/$TS/base.tar.gz.enc"
docker exec "$SRC" rm -rf "/backup/work/$TS"   # 中间明文产物归容器内用户所有：由容器删除，宿主机不留明文副本
# 写完即校验一次：解密认证 + 归档可读（与 verify-latest.sh 同口径）
python3 "$HERE/bin/crypt.py" dec --key "$KEY_FILE" --in "$DATA_DIR/full/$TS/base.tar.gz.enc" --out - | tar -tzf - >/dev/null
cat > "$DATA_DIR/full/$TS/manifest.txt" <<M
backup_ts=$TS
source_container=$SRC
sha256=$(sha256sum "$DATA_DIR/full/$TS/base.tar.gz.enc" | cut -d' ' -f1)
bytes=$(stat -c %s "$DATA_DIR/full/$TS/base.tar.gz.enc")
wal_mode=archive
M
# 保留期清理
find "$DATA_DIR/full" -mindepth 1 -maxdepth 1 -type d -mtime +"$KEEP_DAYS" -exec rm -rf {} +
find "$DATA_DIR/wal" -type f -mtime +"$WAL_KEEP_DAYS" -delete 2>/dev/null || true
echo "OK 全量备份 $TS（$(stat -c %s "$DATA_DIR/full/$TS/base.tar.gz.enc") 字节密文，来源 $SRC）"
