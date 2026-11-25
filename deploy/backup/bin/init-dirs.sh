#!/usr/bin/env bash
# 初始化备份目录的属主与权限（首次部署运行一次）。
# 两个写入方：容器内的 postgres（uid 999：WAL 归档 archive_command、pg_basebackup）与宿主机上运行备份脚本的系统用户
# （建目录、加密落盘、清理过期文件）。宿主机上 uid 999 往往是别的用户，所以属主与权限一律在容器内设置。
# 有 setfacl：精确授权两个写入方。没有：退化为全员可读写——仅限开发环境，生产须用 ACL 或专用备份用户。
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="${NOVA_BACKUP_DIR:-$HERE/data}"
IMAGE="${NOVA_PG_IMAGE:-novacrm-postgres:pg16-jieba}"
ME="${USER:-$(id -un)}"
mkdir -p "$DATA_DIR"
if command -v setfacl >/dev/null 2>&1; then
  docker run --rm -v "$DATA_DIR:/backup" "$IMAGE" bash -euo pipefail -c '
    mkdir -p /backup/wal /backup/full /backup/work && chown -R postgres:postgres /backup && chmod 0700 /backup /backup/wal'
  for d in "$DATA_DIR" "$DATA_DIR/full" "$DATA_DIR/work"; do setfacl -m "u:$ME:rwX" -d -m "u:$ME:rwX" "$d"; done
  setfacl -m "u:999:rwX" -d -m "u:999:rwX" "$DATA_DIR/full" "$DATA_DIR/work"
  setfacl -m "u:$ME:rwX" "$DATA_DIR/wal"
  echo "OK 目录就绪（ACL：$ME 与 uid 999 可写）：$DATA_DIR"
else
  docker run --rm -v "$DATA_DIR:/backup" "$IMAGE" bash -euo pipefail -c '
    mkdir -p /backup/wal /backup/full /backup/work && chown -R postgres:postgres /backup && chmod 0755 /backup && chmod 0777 /backup/wal /backup/full /backup/work'
  echo "警告：系统无 setfacl，备份目录已改为全员可读写——仅限开发环境；生产须使用 ACL 或专用备份用户。目录：$DATA_DIR"
fi
