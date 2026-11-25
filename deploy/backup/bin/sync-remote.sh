#!/bin/bash
# 异地备份同步（A-10，I7 残余收口之一；ADR-041 缺口 3「备份只在本机」的缓解）
#
# 形态：rsync 增量同步备份目录（全量+WAL 归档）到远端目录 NOVA_BACKUP_REMOTE_DIR——
# 单机开发环境的「异地」=另一块盘/另一台主机挂载点；生产形态 = 对象存储（SeaweedFS/云 OSS）
# + 服务端加密，随 OPS §5 的生产部署接入。未配置 NOVA_BACKUP_REMOTE_DIR 时显式退出（不静默）。
#
# 用法：./sync-remote.sh [备份根目录，默认 ./backup/data]
# crontab 见 cron.example（建议每日一次，跟随全量备份之后）。
set -euo pipefail
SRC="${1:-./backup/data}"
DEST="${NOVA_BACKUP_REMOTE_DIR:-}"
if [ -z "$DEST" ]; then
  echo "sync-remote: SKIP——NOVA_BACKUP_REMOTE_DIR 未配置（显式跳过并留痕，不静默）。" >&2
  exit 2   # 约定退出码 2 = 配置缺失；cron 环境应告警而非重试
fi
[ -d "$SRC" ] || { echo "sync-remote: FAIL——备份目录 $SRC 不存在" >&2; exit 1; }
mkdir -p "$DEST"
rsync -a --delete --info=stats1 "$SRC"/ "$DEST"/
echo "sync-remote: OK——$SRC → $DEST（$(find "$DEST" -name '*.enc' | wc -l) 个加密备份在远端）"
