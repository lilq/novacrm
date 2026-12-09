# NovaCRM 本地无 Docker 部署问题清单与解决方案

> 基线：`main` HEAD 3fda13a（1208 版 + 本地开发环境修复）
> 部署环境：WSL2 Ubuntu-24.04（20C/15G/156G 可用），约束：初始无 Docker、sudo 需密码、国内网络
> 部署时间：2026-11-23 ～ 2026-12-09（1122→1129→1206→1208 四轮版本迭代全程实录）
> 文档目的：记录在无 Docker 环境下从零到「web + Android 模拟器双端跑通」遇到的所有问题与解法，
> 作为 `README.md`「快速开始」（docker-compose 路径）之外的**本机原生部署路径**参考

---

## 0. 最终部署形态（免 root / 免 Docker）

| 组件 | 官方路径 | 本机路径 | 说明 |
|---|---|---|---|
| PostgreSQL 16 | compose `novacrm-postgres:pg16-jieba` | conda-forge `postgresql=16` | + 源码编译 pgvector 0.8.1 / pg_jieba 1.1.1，pg_trgm 自带 |
| Redis/Valkey | compose `valkey:8` | conda-forge `redis-server 8.10` | 协议兼容，`--save ""` 关持久化 |
| SeaweedFS | compose `seaweedfs:3.80` | 官方二进制 `weed` | master+volume+filer+s3 单进程 |
| API | compose `novacrm-api` 镜像 | venv + uvicorn | :8000（web 代理）/ :18080（adb reverse 给模拟器） |
| Web | compose `nginx` + 静态 dist | vite dev :5173 | 代理目标改指 :8000 |
| Android | Android Studio | 用户级 SDK + qemu 模拟器 | API 36 x86_64，`-gpu swiftshader_indirect` |

一键脚本：`~/novacrm-services/setup-novacrm.sh`（版本覆盖后全量恢复）+ `start-novacrm.sh`（日常启动）。

**关键前提**：pydantic-settings 的默认值本就是 `localhost`，仅 `.env` 覆盖为 compose 主机名——
启动时用环境变量覆盖（或跑在 `server/` 目录不读 `.env`）即可原生运行，**无需改动配置代码**。

---

## 1. 代码级问题（3 项，均已修复合入 main）

### B1：bigint_safe 中间件不兼容 BaseHTTPMiddleware 分块输出（1208 回归，P0）

- **现象**：web/app 登录后全部接口雪花 ID 为裸数字；app 发出精度丢失的租户 ID → 403 `TENANT.NOT_MEMBER`，
  待办/线索全空；结尾空帧触发 `start_message=None` 的 TypeError（/health 等 500）
- **根因**：`@app.middleware("http")`（eval_sandbox，BaseHTTPMiddleware）使 JSON 响应**分块流出**
  （`more_body: True` 多段），而 [`server/api/bigint_safe.py`](../../server/api/bigint_safe.py) 把
  `more_body=True` 误判为 SSE 透传——既不做 bigint→字符串转换，还在流尾把 `start_message` 置 None
- **修复**：JSON 分块继续缓冲、末帧统一正则转换；按 Content-Type 识别 SSE 保持逐帧透传；
  异常流 fail-open。带分块/SSE 双场景单测验证
- **状态**：✅ 已合入 main（commit 后续版本）；**在作者环境无法复现**的原因：仅当存在
  BaseHTTPMiddleware 层时才触发——与中间件注册顺序相关，值得作者复核 `create_app` 的注册次序

### B2：`@nova/api-client` 工作区依赖未声明（1208 回归，P1）

- **现象**：Metro 报 `Unable to resolve module @nova/api-client`，app 红屏
- **根因**：1208 重构后 `apps/mobile/src/api/client.ts` 引入工作区包，但 `apps/mobile/package.json`
  未声明依赖。npm workspaces 会自动把全部工作区包符号链接到根 node_modules，pnpm 则**必须显式声明**
- **修复**：`apps/mobile/package.json` 增加 `"@nova/api-client": "workspace:*"`（3fda13a）
- **状态**：✅ 已合入 main

### B3：network_security_config 未放行 RN 模拟器 dev server 地址（1208 回归，P1）

- **现象**：app 启动即红屏 `Unable to load script`，`loadJSBundleFromAssets`；Metro 侧无任何请求
- **根因**：AI_SECURITY §6 的 [`network_security_config.xml`](../../apps/mobile/android/app/src/main/res/xml/network_security_config.xml)
  默认禁明文、仅放行 `127.0.0.1/localhost`（为 adb reverse 设计）。但 RN 桥接模式在模拟器上
  固定用 **`10.0.2.2`**（QEMU 宿主别名）做 dev server 探测与拉包——被应用自身的明文策略拦截，
  21ms 内快速失败并回退 assets。注意：`adb shell nc` 不受 networkSecurityConfig 约束，
  连通性测试全通，极易误判为网络问题
- **修复**：domain-config 增补 `<domain>10.0.2.2</domain>`（3fda13a）+ 重编 APK
- **状态**：✅ 已合入 main

> 附注：1124 引入的 `react-native-audio-recorder-player`（`react-native:+` 远古构件 + 裸
> `currentActivity` 在 RN 0.88 被移除）两处问题，作者已以
> `apps/mobile/patches/react-native-audio-recorder-player+3.6.12.patch`（patch-package）方式解决，
> 本地 `setup-novacrm.sh` 中的等效 sed 补丁与之共存无害。

---

## 2. 环境部署问题（非代码问题，按首次出现顺序）

| # | 问题 | 解法 |
|---|---|---|
| 1 | 无 Docker、sudo 需密码 | 免 root 原生方案：conda 装服务、用户级 Android SDK |
| 2 | conda-forge 官方 CDN 国内极慢（20s 仅 1.6MB） | `-c https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/conda-forge/ --override-channels` |
| 3 | PG 缺 `vector`/`pg_jieba` 扩展（KB 迁移强依赖） | conda PG 自带头文件，源码编译 pgvector 0.8.1 + pg_jieba（需递归拉取嵌套子模块 limonp）；**PG 必须锁 16**（19 太新无扩展兼容） |
| 4 | conda PG 的 `pg_config` 报 conda 编译器前缀不存在 | `make CC=gcc CXX=g++` 指定系统编译器 |
| 5 | GitHub 直连不稳定（下载中断/404） | 代理可用时走代理；curl 加 `--retry`；git 浅克隆后子模块缺嵌套依赖需 `git fetch --unshallow` |
| 6 | WSL 无 `unzip` | `python3 -m zipfile -e` 替代 |
| 7 | 模拟器启动：缺 libnss3 / Qt xcb 插件加载失败 | `apt install libnss3 libsm6 libice6 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-xkb1 libxkbcommon-x11-0` 等 12 个包 |
| 8 | KVM 权限拒绝 | `sudo usermod -aG kvm $USER`，当前会话用 `sg kvm -c "..."` 免登出生效 |
| 9 | 模拟器卡「crashdialog 同意」不开机 | `-crash-report-mode disabled` 启动参数 |
| 10 | gradle 全量依赖解析失败 | ① 项目 `gradle.properties` 硬编码 `systemProp...proxyHost=127.0.0.1:7890`——**构建时需代理在线**；② `~/.gradle/init.d/aliyun-mirrors.gradle` 配阿里云镜像兜底（dl.google.com 直连不可达时） |
| 11 | pnpm hoisted 布局下 RN 原生构建找不到依赖 | `@react-native/*` 与 `react-native` 符号链接到 `apps/mobile/node_modules`（pnpm 提升到根，gradle 只查子项目目录） |
| 12 | Metro 无法解析 react-native（符号链接目标在监视范围外） | `metro.config.js` 增加 `watchFolders: [仓库根]` |
| 13 | esbuild/其他包构建脚本被 pnpm 10 默认拦截 | `pnpm-workspace.yaml` 增加 `onlyBuiltDependencies: [esbuild]` |
| 14 | bundle 混入 react 19.3.0/19.3.1 两份 → `useRef of null` 红屏 | `pnpm-workspace.yaml` `overrides` 统一 react/react-dom = 19.3.0（RN 0.88 固定版本） |
| 15 | `@nova/api-client` 工作区包无法解析（B2 同源） | 见上 B2 |
| 16 | app 红屏 `Unable to load script`（B3 同源） | 见上 B3 |
| 17 | RLS 启用（I7）后 seed 以 app 角色执行被拦（查无数据误判重插、插入被拒） | seed 必须以 `novacrm_owner`（SUPERUSER 绕过 RLS）执行；应用运行时由 API 层注入租户上下文不受影响 |
| 18 | ALEMBIC 单事务回滚链：新迁移链中一个失败全部回滚 | 排查单个迁移的 SQL 错误修复后重跑（如 1208 B-G03 对 `agent_runs.trace_id` 的重复加列——i0 建表已有该列，空表 `DROP COLUMN` 后让迁移链重建） |
| 19 | web「快速开始」默认走 compose nginx :80 | vite 代理目标改 `127.0.0.1:8000`，API 直连 uvicorn |
| 20 | 语音/OCR 功能缺模型 | `zh_CN-huayan-medium.onnx` 等大文件不在 git 仓库，按需单独下载 |

---

## 3. 运行时注意事项

- **FLAG_SECURE 防截屏**（1208 起 MainActivity 全局开启，AI_SECURITY §6）：`adb exec-out screencap`
  对本 app 截图恒为纯黑——**这是安全特性**；UI 验证改用
  `adb shell uiautomator dump /sdcard/ui.xml && adb shell cat /sdcard/ui.xml`
- **torch/transformers/faster-whisper/rapidocr 等重型 AI 依赖**为懒加载，核心 CRM 闭环可不安装；
  语音转写 / OCR / 语义检索用到时再补装
- worker / scheduler / ClamAV / doc-convert 未在原生模式启动：规则引擎后台任务、病毒扫描、
  文档格式转换不可用；批量规则可用 demo.sh 第 6 步的手工触发方式替代
- 模拟器长期运行偶发进程退出：重启后需重设 `adb reverse tcp:18080 tcp:18080` 与
  `adb reverse tcp:8081 tcp:8081`

---

## 4. 一键脚本与招聘考察通道（原生模式用法）

| 脚本 | 用途 |
|---|---|
| `~/novacrm-services/setup-novacrm.sh` | 版本覆盖/GitHub 重克隆后的全量恢复：本地配置重做（vite 代理/metro watchFolders/.npmrc/workspace overrides）→ pnpm install → RN 符号链接 → 音频库补丁 → network_config 放行 10.0.2.2 → sqlglot 补装 → 服务启动 → 迁移+种子（owner 角色）→ Metro |
| `~/novacrm-services/start-novacrm.sh` | 日常启动：PG/Redis/SeaweedFS/API×2/Web（幂等跳过已启动） |

README「招聘方快速考察通道」三条在本机原生模式下的验证结论（2026-12-09）：

| 通道 | 原生模式用法 | 结果 |
|---|---|---|
| 5 分钟看懂架构 | `docs/build/BUILD_ARCHITECTURE.md` | ✅ 文档随仓库分发 |
| 3 分钟跑通业务闭环 | `BASE=http://127.0.0.1:8000/api/v1 bash deploy/demo.sh`（compose 模式不加 BASE） | ✅ 六步全过：登录→建线索（三列制加密）→立项→跟进+任务→审计→规则引擎 8 条全执行 |
| 10 分钟验证工程质量 | `make gate PY=<venv>/bin/python`（或建符号链接 `server/.venv`） | ✅ PASS：411 passed + 48 db 用例按标记跳过 + 红线评测/7 个静态机检全绿 |

后续代码更新流程：`git pull` → `setup-novacrm.sh` →（仅原生依赖变化时）`gradlew assembleDebug`。
