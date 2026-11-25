# 备份与恢复演练记录（I7；OPS §5）

> 每次演练在本文件追加一节。口径：RPO ≤ 5 分钟（WAL 归档周期）；RTO 主库故障切热备 ≤ 30 分钟、整机级灾难从备份恢复 ≤ 4 小时。
> 本记录只证明**备份可恢复、可恢复到指定时刻**；主备切换演练（每半年）与异地备份同步尚未进行，见文末「未完成」。

## 演练 1 — 2026-11-25（开发机，全流程首次打通）

**环境**：WSL2 单机 docker compose；数据库 `novacrm` 72 MB（约 80 个测试租户的数据）；镜像 `novacrm-postgres:pg16-jieba`（PostgreSQL 16.16）。

**拓扑**：主库 `postgres-primary`（`wal_level=replica`、`archive_mode=on`，`archive_command` 归档到备份目录）→ 复制槽 `standby1` → 热备 `postgres-standby`（流复制，只读）。
全量备份在热备容器内执行，不占用主库。

### 步骤与结果

| 步骤 | 命令 | 结果 |
|---|---|---|
| 目录 / 密钥 / 归档初始化 | `init-dirs.sh`、`init-key.sh`、`enable-archiving.sh` | 通过。复制角色与复制槽以数据库回读确认；主库 `pg_stat_replication` = `standby1 state=streaming`，复制槽 `active=true` |
| 全量备份（从热备拉取） | `pg-backup.sh` | **通过**：`20261125T194927`，密文 14,529,412 字节，耗时 1.7 秒，来源 `novacrm-postgres-standby` |
| 每日解密校验 | `verify-latest.sh` | **通过**：SHA-256 与清单一致、AES-256-GCM 认证通过、归档 1943 个文件（含 `PG_VERSION`、`global/pg_control`） |
| 篡改检测 | 改动密文 1 个字节后 `verify-latest.sh` | **按预期失败**（退出码 1，`密文校验和与清单不符`）；还原后重新通过 |
| 加解密回归 | `crypt_selftest.py` | **通过**：0 字节 ~ 20 MB 共 6 个尺寸往返一致；篡改 / 截断 / 尾部追加 / 文件头损坏一律被拒且不留文件 |
| **时间点恢复（PITR）** | `pitr-drill.sh` | **通过，见下** |

### PITR 对账明细

流程：打标记 A → 做一份新全量备份 → 打标记 B → 记录目标时刻 T 与 5 张表的行数 → 打标记 C（T 之后）→ 把备份恢复到**临时实例**并用归档 WAL 回放到 T → 对账。

```
→ 目标时刻 T = 2026-11-25 11:49:31+00（UTC）
=== 对账（恢复到 T 之后）
  标记行：A、B 在，C 不在 ✓
  ✓ sys_tenant         恢复后=806  T 时刻主库=806
  ✓ crm_customer       恢复后=776  T 时刻主库=776
  ✓ crm_opportunity    恢复后=624  T 时刻主库=624
  ✓ agent_runs         恢复后=462  T 时刻主库=462
  ✓ ai_plan            恢复后=153  T 时刻主库=153
  恢复到的时间点: 2026-11-25 19:49:29.161852+08
=== RTO（从开始解密到可查询）：7 秒
```

- 恢复到的时间点落在 T 之前最后一个提交（19:49:29），T 之后的提交（标记 C）被排除——证明是真正的按时刻恢复，而非「恢复到最新」。
- **RTO = 7 秒**（解密 + 解包 + 回放 + 提升为可查询），对比目标「整机 ≤ 4 小时」达标。
  注意这是 72 MB 开发库的数字，不代表生产数据量下的耗时；生产演练须在生产量级的副本上重测。
- **RPO**：主库 `pg_stat_archiver` 显示 `failed=0`，WAL 段随事务持续归档；5 分钟窗口取决于 `archive_timeout`（未设置时仅在段写满或手工切换时归档，
  低写入量库的实际 RPO 可能大于 5 分钟——见「未完成」）。

### 演练中发现并修复的问题（均为本次新增脚本/配置的缺陷）

1. `enable-archiving.sh` 的 `docker exec` 没带 `-i`：psql 读到空输入、什么也没执行却返回成功，脚本因此**误报「就绪」**（复制角色实际未创建）。
   已改为带 `-i`，并增加以数据库回读为准的校验。
2. 热备基线复制被拒：镜像默认的 `pg_hba.conf` 只放行本机的复制连接。已在初始化脚本与 `enable-archiving.sh` 中补上容器网段的复制连接规则。
3. compose 会先吃掉命令里的 `$变量`：热备启动命令里容器 shell 用的变量必须写成 `$$`，否则数据目录被替换成空串。
4. 备份目录属主是容器内的 postgres（宿主机上对应另一个用户），宿主机脚本无权读写：目录初始化、产物目录放开读权限、中间产物清理均改由容器内执行；
   本机无 `setfacl`，退化为全员可读写（仅限开发环境）。
5. `crypt.py` 首版按固定长度分帧，文件超过一个分块（8 MB）时解密失败——**备份看似成功却恢复不出来**。改为每块带长度前缀，
   并新增 `crypt_selftest.py` 作为改加密格式后的必跑项。
6. `verify-latest.sh` 的校验行格式写反，且未对照清单里的哈希；PostgreSQL 的 `recovery_target_time` 不接受 `T…Z` 写法；
   演练脚本的故障判定把「恢复期间拒绝连接」的正常日志误判为失败。均已修正。

### 未完成（2026-11-25 A-10 更新：前三项状态变化，见文末追记）

- 异地备份同步（〔O7〕）：**脚本已就绪（sync-remote.sh + cron 示例）**；远端目录/对象存储凭据与选型未定（接入即生效）。
- KMS 包裹密钥：现为密钥文件（依赖 OpenBao，§6A-1 登记 I8）。
- 主备切换演练（每半年）：**安全部分已演练（2026-11-25：停主→备只读服务→主恢复→复制自动续流）**；promote 全切换随 staging 执行（预案见文末追记）。
- ~~`archive_timeout` 未设置~~：**已配置 300s**（2026-11-25，RPO ≤5 分钟保证）。
- 生产量级下的 RTO 未测。

---

## 追记（2026-11-25 · A-10 I7 残余收口）

**archive_timeout**：主库 `archive_timeout=300s` 已配置（compose 参数，重启生效实测 `SHOW archive_timeout = 5min`）
——低写入量时段 WAL 归档也有 ≤5min RPO 上界（ADR-041 缺口 3 收口）。

**主备切换演练（安全部分，2026-11-25 实测）**：
1. 演练前：standby 处于流复制（`pg_stat_wal_receiver` status=streaming），replay lag ≈6 分钟（低写入量时段 + archive_timeout 未启用期间的存量间隙）；
2. **停主库** → standby 只读查询正常服务（crm_customer 832 行可读）——「主不可达时备可读」验证通过；
3. **重启主库** → standby 流复制自动恢复（status=streaming, receiver_ok=t），应用连接主库读写正常；
4. **promote 全切换不在开发机执行**（显式登记）：promote 后原主回来会双主冲突，需完整重建主从拓扑
   （pg_basebackup 重做基线），该演练属 staging/生产发布流程的一部分——随 staging 环境就绪执行，
   脚本口径 = `pg_ctl promote` + 应用连接串切 standby + 原主降级重建，已写入本记录作为预案。

**异地同步**：`deploy/backup/bin/sync-remote.sh` 新增（rsync 增量 → `NOVA_BACKUP_REMOTE_DIR`；
未配置显式退出 exit 2 留痕不静默；cron.example 追加每日任务）。生产形态 = 对象存储 + 服务端加密，
随 OPS §5 生产部署接入。**KMS 包裹登记**：备份密钥 KMS 包装依赖 OpenBao（§6A-1 错位登记：I8），
当前密钥文件权限模型不变。

**APP 轨迹（登记，条件不具备）**：后台定位技术验证与真机验证仍需 Android 模拟器/真机（本机无 adb/emulator）；
现实现为前台采集（TrackScreen `Geolocation.getCurrentPosition`，页面告知成员口径），与 ADR-041 A.11 一致。
