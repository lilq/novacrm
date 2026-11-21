# NovaCRM I0 验收记录（BUILD_ITERATIONS §3 + BUILD_CONTRACTS §4 I0 行）

> 状态：**开发自测通过，待与用户联合验收**。日期：2026-11-21。
> 本文件是 DoD 第 9/10 条「GATE 留证」的 I0 落点；验收结论逐条可复跑（命令随条目给出）。

## 1. 业务闭环演示（deploy/demo.sh）

- ✅ 登录 → 建线索（手机号三列制）→ **立项一个事务生成 客户+联系人+商机（stage=init）** → 记跟进 → 建任务 → 审计可见（3 条）
- ✅ 规则引擎 AI 全关运行：`task_overdue affected=20 / lead_stale_mark affected=4985`，DB 核验 `actor_type=3(rule)`

## 2. GATE-0 逐条机检（BUILD_CONTRACTS §2）

| # | 门槛 | 结果 | 证据 |
|---|---|---|---|
| G0-1 | 出站默认拒绝 | **PASS** | ① worker 内 `curl https://example.com` → `CONNECT tunnel failed, response 407`（smokescreen 白名单空）；② `http://169.254.169.254` → `Egress proxying is denied`；③ internal 直连外网 DNS/路由均断（四路断言全过，见部署记录）；载体：internal 网络 + DOCKER-USER DROP（deploy/egress/egress-guard.sh）+ Smokescreen v0.1.0（sha256 校验）+ dnsmasq 内网 resolver |
| G0-2 | 两条 CI 脚本 | **PASS** | `check_architecture.py`（59 文件 PASS）、`check_manifest.py`（差集=0，禁 kind=dev/裸名）、补 `check_contracts.py`（8 契约版本齐全） |
| G0-3 | global_forbidden | **PASS** | 10 项清单（global_forbidden.yaml，config_overridable=false）；红线 35 用例含「10 op × 2 档声明 → FORBIDDEN」20 断言 |
| G0-4 | 全局止血 | **PASS** | `ff_kill_switch` 平台级开启 → flags API 即时返回 on；止血期间 rules 三条规则照常运行（actor_type=rule）；AI 入口 `KILL.RUNNING` 语义在 ai/gateway.py 就绪（I1 接入） |
| G0-5 | 治理列先加后启用 | **PASS** | `scripts/governance_baseline.py`：17 表五列齐全 NOT NULL、`data_class IS NULL`=0、应用角色无 BYPASSRLS（novacrm_owner/novacrm_app 双角色拆分）；I0 未启用依赖该列的判定（顺序合规〔O12④〕） |
| G0-6 | 端点登记 | **PASS** | `ai/config/model_endpoints.yaml`（endpoints 为空=无 AI 出站）；运行期 `get_endpoint()` 未登记即拒；kind=dev 扫描在 check_manifest + check_contracts 双保险 |
| G0-7 | 红线 CI 骨架 | **PASS** | `ai/evals/redteam/{authz,injection,prompt_leak,citation}/` 35 用例全绿（pytest 本地 0.21s，无 Langfuse/ClickHouse 依赖；安全类全部确定性断言，无 LLM judge） |
| spike | pg_jieba@PG16 | **PASS** | `pg_jieba.so + vector.so` 编译进 novacrm-postgres:pg16-jieba（Dockerfile 按 tag v2.0.1 钉扎）；initdb `CREATE EXTENSION pg_jieba` 成功 |

## 3. 性能验收（种子 1 万条，容器内直测 scripts/perf_check.py）

| 项 | 目标 | 实测 | 结论 |
|---|---|---|---|
| 列表 P95 | <500ms | **6ms**（P50 5ms） | PASS |
| 详情 P95 | <800ms | **3ms**（P50 2ms） | PASS |
| WS 建连 | <2s | **8ms** | PASS |

## 4. 其他 DoD 项

- ✅ 迁移可重放：空库 `alembic upgrade head` → 24 表（复跑两次验证）
- ✅ `docker compose up -d`（core profile 8 容器）一次成功；健康检查齐备
- ✅ 种子/重置：`scripts/seed.py`（1 万条 + 逾期样本）+ `deploy/reset-demo.sh`（一键）
- ✅ 安全：Argon2id(64MB/3/4)、5 次失败锁 15min（退避 15m/1h/6h）、JWT 15min 只含 sub/sid/exp、X-Tenant-Id 必填 400 TENANT.REQUIRED、登录 20/min 限流 429、手机号 cipher/hash/mask 三列制（DB 复核无明文）、跨租户 403 TENANT.NOT_MEMBER、审计 append-only
- ✅ 文档：docs/{design,build} 已入仓；本文件为 I0 验收记录
- ✅ 开关：I0 flag 清单登记（ff_egress_deny/ff_contract_ci/ff_global_forbidden/ff_kill_switch/ff_org_roles/ff_mobile_app/ff_migration）

## 5. 已知限制 / 下一步

1. **RLS 未启用**（I7）：应用层 tenant_id 过滤已全量落地；I7 按 BUILD_CONTRACTS §3.10 硬口径开启。
2. **审计哈希链**（prev_hash/row_hash/seq）I8 落列；I0 仅 append-only 语义。
3. **caller_tokens** 已在服务端产出（resolve_membership），I1 GATE-1 落闭包属性测试与 `visible()` 判定。
4. **APP 真机/模拟器验证**：APK 构建与模拟器进行中，见 deploy/mobile-notes.md。
5. litellm（I1）、scheduler/worker-standard（I2）未部署——按迭代节奏。

## 6. APP（React Native）验证补充（2026-11-21）

- ✅ RN 0.88 bare 模板（apps/mobile），React Navigation 底部 5 Tab：工作台/线索/客户/任务/Inbox
- ✅ debug APK 构建成功（gradle 8.x + AGP，JDK21，Android SDK platform-36）
- ✅ WSL2 KVM 无头模拟器（android-34 google_apis x86_64）安装运行通过
- ✅ 与 PC 同源接口登录成功 → 工作台/线索列表（1 万条种子）/Tab 全部渲染
- 过程中修复的两个真实缺陷：
  1. **WSL2 mirrored 网络模式下模拟器 10.0.2.2 落到 Windows 侧**（返回 502 空体）——改用 `adb reverse tcp:18080 → WSL:80` 隧道，BASE_URL 指向 127.0.0.1:18080（开发口径）
  2. **雪花 ID JS 精度丢失**（399428938440380416 → 399428938440380400，触发 TENANT.NOT_MEMBER）——新增 `api/bigint_safe.py` ASGI 中间件，全部 >2^53 整数在 JSON 输出层转字符串（前端按字符串消费 id；Web 端同样受益）
- 开发期运行方式：`cd apps/mobile && npm start`（Metro）+ `adb reverse tcp:8081 tcp:8081 && adb reverse tcp:18080 tcp:80` + 模拟器安装 app-debug.apk

## 7. 「用户遍布国内外」的承接（2026-11-21 用户输入）

**查证结论**：设计文档已有相关定案，本输入是 OPS 开放问题 1（部署厂商待定）的决策输入，不改变 I0 交付。

| 项 | 口径 | 出处 |
|---|---|---|
| 用户场景（**用户已澄清 2026-11-21**） | **国内子公司的业务人员去国外出差找项目**——数据主体为国内租户，海外为出差访问场景 | ADR-027（BUILD_DECISIONS）；印证：PRD §5.9「海外工程新闻」采集源 |
| 部署基线（ADR-027 定案） | **一期单区域（国内云）**；生产选型必须含国际链路质量维度 + 静态资源 CDN；出差弱网由 APP 离线写三类（I2/I8）+ WS 补发（I0 已实现）保障；多区域仅在体验不达标时触发评估 | ADR-027 → OPS §1.1 开放问题 1 |
| 语言 | 一期仅简体中文；**文案已全部迁移 i18n 资源文件**（react-i18next，zh-CN 唯一资源），多语言为 P2 | PRD §11「文案走 i18n 资源文件预留」——已执行 |
| 时区 | 后端 UTC timestamptz 存储（TECH §2，I0 已合规）；**展示层新增 fmtTime/fmtDate（i18n.ts，默认 Asia/Shanghai）**，用户偏好时区设置项随 P2 多语言开放 | 展示层此前直出 UTC ISO 串的缺陷已修 |
| 模型面 | 云 LLM 国内外供应商均可经 `ai_model_endpoint` 登记 + egress 白名单按域登记；BYOK 密级上界只降不升 | SECURITY SG18、TECH 〔T90〕 |
| 推送/地图 | APNs（国外可达）+ 国内厂商通道双通道；高德/腾讯按商业例外登记 | TECH §1.2 |
