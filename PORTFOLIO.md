# PORTFOLIO · NovaCRM 项目说明

本文件是 NovaCRM 的作者说明与岗位意向页。仓库入口与技术内容见 [README.md](README.md)。

## 这是什么项目

NovaCRM 是我独立完成的 **AI 工程作品集项目**——从 PRD、架构设计到治理与评测的完整工程实践，覆盖三个岗位方向的完整能力：

| 方向 | 在本项目中的体现 |
|---|---|
| **AI 全栈开发** | React 19 SPA + React Native 移动端 + FastAPI 后端 + PostgreSQL/pgvector 数据层 + LLM Gateway——双端 1:1 全链路打通 |
| **AI 系统架构** | 模块化单体 + 三内核（Policy/Context/Evidence）+ 权限四源交集 + 审计哈希链 + 多租户 RLS；11 份设计文档历经 15 轮评审修订 |
| **FDE（AI 落地交付）** | 3 分钟业务闭环演示脚本、可插拔行业包设计、AI 能力验证平台（RAG / Text2SQL / 语音 / 多模态 / 评测全部在真实业务落点验证） |

## 招聘方快速考察通道

- **5 分钟看懂架构** → [`docs/build/BUILD_ARCHITECTURE.md`](docs/build/BUILD_ARCHITECTURE.md) 或[文档站 · 施工图](https://lilq.github.io/novacrm/build/BUILD_ARCHITECTURE/)
- **3 分钟跑通业务闭环** → `bash deploy/demo.sh`（种子账号 `demo@nova.cn`，仅本地开发档）
- **10 分钟验证工程质量** → `make gate`（470+ 测试 + 红线评测，fail-closed）

## 项目时间线

仓库于 2026-12-08 公开，属于把本机长期迭代的成果整理后开源，不是两天写成的项目。可核对的过程证据：

| 证据 | 位置 |
|---|---|
| 设计评审快照（2026-11-25 时点） | `docs/review/snapshots/` |
| 历轮评审问题清单（N1–N192，含阶段 A/B/C/D 与安全、评测、选型复核） | `docs/review/README.md` |
| 决策记录（ADR）与需求追溯矩阵 | `docs/build/BUILD_DECISIONS.md`、`BUILD_TRACEABILITY.md` |
| 文档版本与变更记录 | 各设计文档末尾「变更记录」小节 |

## 可复现证据

| 想验证的东西 | 命令 / 产物 |
|---|---|
| 静态门禁 + 单测 + 红线评测 | `make gate` |
| 完整门禁（含 RLS 双租户集成、golden、E2E） | `make gate-full` |
| 评测报告落盘 | `make nightly` → `server/reports/` |
| 发布门禁（G1 结论落库） | `make release-gate` |
| iOS 云端构建 + 模拟器「登录→工作台」 | `.github/workflows/ios-build.yml`，产物 `ios-e2e-artifacts` |
| 依赖清单与锁文件一致性 | `make gen-locks`，CI `deps-check` 断言 |

## 联系方式

📧 **lileiqiang-123@163.com** · GitHub：[@lilq](https://github.com/lilq)

> 欢迎岗位机会、技术交流与项目合作；如需架构走读或现场演示，邮件即可约时间。
