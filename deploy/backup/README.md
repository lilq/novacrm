# 备份与恢复（I7；OPS §5）

## 组成

| 部件 | 位置 | 说明 |
|---|---|---|
| 主库 WAL 连续归档 | `deploy/docker-compose.yml` 的 `postgres-primary.command` | `archive_mode=on`，`archive_command` 把 WAL 段复制到 `data/wal/` |
| 热备 | compose 服务 `postgres-standby`（profile `backup`） | 经复制槽 `standby1` 流复制；**全量备份从热备拉取，不压主库** |
| 全量备份 | `bin/pg-backup.sh` | `pg_basebackup -X none -F t -z` → gzip → AES-256-GCM 加密 → 立即解密校验 → 写清单 |
| 每日解密校验 | `bin/verify-latest.sh` | 对照清单里的 SHA-256 → 解密认证 → 归档内有 `PG_VERSION` 与 `global/pg_control` |
| 时间点恢复演练 | `bin/pitr-drill.sh` | 恢复最新备份到临时实例并回放归档 WAL 到指定时刻，用标记行与关键表行数对账，输出 RTO |
| 加解密 | `bin/crypt.py`（回归自测 `bin/crypt_selftest.py`） | AES-256-GCM，分块 + 长度前缀 + 结束块；任何篡改/截断都被拒且不留半成品 |
| 目录 / 密钥 / 归档初始化 | `bin/init-dirs.sh`、`bin/init-key.sh`、`bin/enable-archiving.sh` | 首次部署各运行一次（`enable-archiving.sh` 幂等） |

## 首次启用

```bash
cd <仓库根目录>
# 0) .env 里设置：NOVA_REPLICATION_PASSWORD（复制口令）、NOVA_BACKUP_KEY_FILE（密钥文件路径，放在仓库之外）
deploy/backup/bin/init-key.sh /secure/path/outside/repo/backup.key     # 只运行一次；密钥丢失 = 备份不可恢复
# 1) 主库按归档参数启动（已有数据卷的库会被重建容器，停机约十几秒）
docker compose --env-file .env -f deploy/docker-compose.yml up -d --no-deps postgres-primary
deploy/backup/bin/init-dirs.sh
deploy/backup/bin/enable-archiving.sh                                 # 复制角色 + 复制槽 + 连接白名单（回读校验）
# 2) 热备
docker compose --env-file .env -f deploy/docker-compose.yml --profile backup up -d --no-deps postgres-standby
# 3) 第一份全量备份 + 校验
NOVA_BACKUP_KEY_FILE=/secure/path/outside/repo/backup.key deploy/backup/bin/pg-backup.sh
NOVA_BACKUP_KEY_FILE=/secure/path/outside/repo/backup.key deploy/backup/bin/verify-latest.sh
```

> 变量插值读的是仓库根目录的 `.env`，所以命令要带 `--env-file .env`（compose 默认只读 compose 文件所在目录的 `.env`）。

## 日常调度（见 `cron.example`）

| 作业 | 频率 | 保留 |
|---|---|---|
| 全量备份 `pg-backup.sh` | 每日 02:30（含过期清理） | 全量 30 天（`NOVA_BACKUP_KEEP_DAYS`） |
| WAL 归档 | 持续（主库 `archive_command`） | 7 天（随全量备份作业清理；即 PITR 窗口） |
| 解密校验 `verify-latest.sh` | 每日 03:00 | 非零退出即告警 |
| PITR 演练 `pitr-drill.sh` | 每季度（OPS §5），建议先在每月自动跑一次 | 记录归档到 `docs/build/BACKUP_DRILL_RECORD.md` |

## 目标与实测

OPS §5：RPO ≤ 5 分钟（WAL 归档周期）、RTO 主库 ≤ 30 分钟 / 整机 ≤ 4 小时。
实测记录见 `docs/build/BACKUP_DRILL_RECORD.md`（每次演练追加：数据量、RTO、对账结果）。

## 未完成（如实列出）

- **异地**：备份只落在本机 `deploy/backup/data/`。同步到另一可用区的对象存储（〔O7〕）需要凭据与存储选型，
  尚未接入——单机损毁时备份会一起丢，这是当前最大的缺口。
- **KMS 包裹密钥**：v1 是密钥文件（0600，放在仓库之外）；信封加密 / KMS 托管未做。
- **主备切换演练**（每半年）：热备已可流复制，但「主库故障切热备 ≤ 30 分钟」的切换流程与演练未做。
- **目录权限**：本机无 `setfacl`，`init-dirs.sh` 退化为备份目录全员可读写（仅限开发环境）；生产须用 ACL 或专用备份用户。
- **归档/热备的告警**：复制中断、归档失败（`pg_stat_archiver.failed_count`）尚无告警规则——
  需要 postgres_exporter（见 `deploy/observability/prometheus/rules-pending/README.yml`）。
