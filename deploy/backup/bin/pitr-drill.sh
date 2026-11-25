#!/usr/bin/env bash
# PITR（时间点恢复）演练（I7 备份；OPS §5「每季度一次 PITR 演练，记录归档」）：把最新备份恢复到一个**临时实例**，
# 用归档 WAL 回放到指定时刻，再用标记行与关键表行数对账，最后给出实测 RTO。
#
# 流程：打标记 A → 做一份新的全量备份 → 打标记 B → 记录目标时刻 T 与关键表行数 → 打标记 C（T 之后，应被排除）
#       → 解密恢复 → 回放到 T → 对账（A、B 在，C 不在；关键表行数等于 T 时刻）→ 输出 RTO → 清理临时实例。
# 用法：pitr-drill.sh [RFC3339 目标时刻]（默认取备份后的当前时刻）。不影响主库与热备。
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="${NOVA_BACKUP_DIR:-$HERE/data}"
KEY_FILE="${NOVA_BACKUP_KEY_FILE:?请设置 NOVA_BACKUP_KEY_FILE}"
IMAGE="${NOVA_PG_IMAGE:-novacrm-postgres:pg16-jieba}"
NAME="novacrm-pitr-drill"; VOL="novacrm_pitr_drill_data"
PSQL=(docker exec -i novacrm-postgres psql -U novacrm_owner -d novacrm -qtA -v ON_ERROR_STOP=1)
TABLES="sys_tenant crm_customer crm_opportunity agent_runs ai_plan"
cleanup() {   # 只清理演练自己的产物：临时实例、临时卷、解包目录与主库上的标记表（不动任何备份与归档）
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  docker volume rm "$VOL" >/dev/null 2>&1 || true
  rm -rf "$DATA_DIR/work/drill"
  [ -n "${PSQL:-}" ] && "${PSQL[@]}" -c "DROP TABLE IF EXISTS ops_drill_marker" >/dev/null 2>&1 || true
}
trap cleanup EXIT
cleanup
[ -n "$(ls -1d "$DATA_DIR"/full/*/ 2>/dev/null)" ] || { echo "没有任何全量备份，先运行 bin/pg-backup.sh"; exit 2; }

"${PSQL[@]}" <<'SQL'
DROP TABLE IF EXISTS ops_drill_marker;
CREATE TABLE ops_drill_marker(id bigserial PRIMARY KEY, tag text NOT NULL, at timestamptz NOT NULL DEFAULT now());
SQL
"${PSQL[@]}" -c "INSERT INTO ops_drill_marker(tag) VALUES ('A_before_backup')"
echo "→ 重新做一份全量备份（保证备份新于标记 A）"
NOVA_BACKUP_DIR="$DATA_DIR" NOVA_BACKUP_KEY_FILE="$KEY_FILE" "$HERE/bin/pg-backup.sh"
"${PSQL[@]}" -c "INSERT INTO ops_drill_marker(tag) VALUES ('B_before_target')"
sleep 2
# PostgreSQL 的 recovery_target_time 不接受 ISO 的「T…Z」写法：用「空格分隔 + 时区偏移」，按 UTC 记
TARGET="${1:-$(date -u '+%Y-%m-%d %H:%M:%S+00')}"
echo "→ 目标时刻 T = $TARGET（UTC）"
sleep 3
"${PSQL[@]}" -c "INSERT INTO ops_drill_marker(tag) VALUES ('C_after_target')" -c "SELECT pg_switch_wal()" >/dev/null
sleep 3   # 留出 archive_command 复制 WAL 段的时间
declare -A EXPECT=()
for t in $TABLES; do EXPECT[$t]="$("${PSQL[@]}" -c "SELECT count(*) FROM $t")"; done

LATEST="$(ls -1d "$DATA_DIR"/full/*/ | sort | tail -1)"
START=$(date +%s)
mkdir -p "$DATA_DIR/work/drill"
python3 "$HERE/bin/crypt.py" dec --key "$KEY_FILE" --in "${LATEST}base.tar.gz.enc" --out "$DATA_DIR/work/drill/base.tar.gz"
docker volume create "$VOL" >/dev/null
docker run --rm -v "$VOL:/data" -v "$DATA_DIR:/backup" "$IMAGE" bash -euo pipefail -c "
  tar -xzf /backup/work/drill/base.tar.gz -C /data
  touch /data/recovery.signal          # 存在该文件 = 以归档恢复模式启动
  chown -R postgres:postgres /data"
docker run -d --name "$NAME" --network none -v "$VOL:/var/lib/postgresql/data" -v "$DATA_DIR:/backup:ro" \
  -e TZ=UTC "$IMAGE" postgres \
  -c restore_command='cp /backup/wal/%f %p' -c recovery_target_time="$TARGET" -c recovery_target_action=promote \
  -c hot_standby=off -c archive_mode=off >/dev/null
echo "→ 临时实例已启动，回放归档 WAL 到 T…"
for i in $(seq 1 120); do   # 最长等 10 分钟
  st="$(docker exec -i "$NAME" psql -U novacrm_owner -d postgres -qtA -c 'SELECT not pg_is_in_recovery()' 2>/dev/null | tr -d '[:space:]' || true)"
  [ "$st" = "t" ] && break
  # 只匹配真正的恢复失败特征：恢复期间 hot_standby=off，探测连接被拒会打 FATAL "the database system is starting up"，那是正常现象
  docker logs "$NAME" 2>&1 | grep -qiE 'PANIC|could not locate (a required|record)|invalid checkpoint|invalid value for parameter|recovery ended before|could not read|restore_command failed' \
    && { docker logs "$NAME" 2>&1 | grep -E 'PANIC|FATAL|ERROR' | tail -12; exit 5; }
  sleep 5
done
[ "${st:-}" = "t" ] || { echo "恢复超时"; docker logs "$NAME" 2>&1 | tail -20; exit 6; }
docker exec -i "$NAME" psql -U novacrm_owner -d postgres -qtA -c "CHECKPOINT" >/dev/null 2>&1 || true
RTO=$(( $(date +%s) - START ))
DPSQL=(docker exec -i "$NAME" psql -U novacrm_owner -d novacrm -qtA -v ON_ERROR_STOP=1)
echo "=== 对账（恢复到 T 之后）"
TAGS="$("${DPSQL[@]}" -c "SELECT string_agg(tag, ',' ORDER BY id) FROM ops_drill_marker")"
FAIL=0
[ "$TAGS" = "A_before_backup,B_before_target" ] && echo "  标记行：A、B 在，C 不在 ✓" || { echo "  标记行不符：$TAGS"; FAIL=1; }
for t in $TABLES; do
  got="$("${DPSQL[@]}" -c "SELECT count(*) FROM $t")"
  [ "$got" = "${EXPECT[$t]}" ] && r="✓" || { r="✗"; FAIL=1; }
  printf '  %s %-18s 恢复后=%s  T 时刻主库=%s\n' "$r" "$t" "$got" "${EXPECT[$t]}"
done
docker exec -i "$NAME" psql -U novacrm_owner -d novacrm -qtA -c "SELECT '恢复到的时间点: ' || pg_last_xact_replay_timestamp()" | sed 's/^/  /'
echo "=== RTO（从开始解密到可查询）：${RTO} 秒；备份 ${LATEST}；$( [ $FAIL = 0 ] && echo '结果：达标（数据一致）' || echo '结果：不达标（存在不一致）')"
[ $FAIL = 0 ]
