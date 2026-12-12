# 评审文档归档

- `NovaCRM_自进化机制迁移实施方案_self-evolving-agent-harness对标_20261212.md`——对标自进化教学项目的机制迁移方案 v1.1（**已实施**）：EV1–EV9 九项全部落地（paired replay 严格增益门/发布哈希强校验/记忆乐观锁与修订链/记忆只供对照原则/请求级分桶灰度守卫/改进闭环证据链/半自动 Skill 演化 worker/逐笔授权/lease 续跑），§9.1 十项实施期调整（含 sync_registry 升版本缺陷修复）；单测 +71、迁移 5 个（head ac3d4e5f6a7b8）、业务连通演练 `scripts/verify_evolution_chain.py` 12/12；3 项文件大小既有漂移（plan_service/copilot/AiTeamScreens）保持红待责任方处置
- `NovaCRM_Agent内核机制迁移实施方案_prodagent对标_20261212.md`——对标 prodagent 运行时内核的机制迁移方案 v1.0：M1–M10 十项（事件流/重放恢复/确定性测试/回放观测等）与 S0–S5 六阶段，核心增量 `ai_run_events` append-only 事件流 + 单一折叠入口 RunRecorder.apply

- `NovaCRM_三项未完成能力实施计划_20261210.md`——README 三处标注（shadcn/ui / Pydantic AI / 双端 1:1）的落地计划 v2：实测基线、阶段 0 度量与门禁基建、token 化与 55 路由六波迁移、runner 治理上下文与 shadow→canary→default、双端〔R6〕口径，含 10 项独立评审勘误
- `NovaCRM_三项未完成能力验证报告_20261210.md`——对上述计划的**独立验证报告**：逐条实测矩阵（0.1–5）、14 项验证中发现并修复的缺陷（含 shadow 双跑 ImportError、G4 门禁空数据放行、legacy ok 口径不一致）、3.3 转默认的结构性阻塞链与复验命令
- `NovaCRM_本地无Docker部署问题清单与解决方案_20261209.md`——WSL2 免 Docker/免 root 原生部署实录(1122→1208 四轮迭代)：3 项代码级问题(bigint_safe 分块/@nova 依赖未声明/模拟器明文放行)与 20 项环境问题清单、一键脚本与运行时注意事项
- `NovaCRM_1125问题清单与解决方案_20261126.md`——Phase A 阻塞项 / Phase B 未完成项 / Loop Engineering 补全项清单(评审基线 HEAD 0e78651)
- `NovaCRM_阶段CD问题清单与解决方案_v1.1_20261127.md`——阶段 C/D 22 项问题(4 P0 漂移 + 触发器事件源 + OTel 硬依赖等;含第二评审修订;基线 HEAD 7f3d9e4)
- `NovaCRM_AI评测合规与最佳实践评审_20261208.md`——AI_EVAL_DESIGN v0.13 / PRD v0.35 对照、社区最佳实践差距、本轮门禁落库/对抗桩/成本隔离/资产治理修复及后续路线
- `NovaCRM_观测与容量修复验证清单_20261204.md`——Langfuse 观测、连接池/慢查询/事务、内存与事件循环修复的第三方可验证清单
- `NovaCRM_安全实现差距与加固说明_20261208.md`——AI_SECURITY_DESIGN SG1–SG23 对照、OWASP ASVS/API Top10/MASVS 差距、P0 台账/下载 ticket/内部服务认证/MFA 强制等落地；v1.2 二次复核补审计链全覆盖/写限流/导出闸/同意门控/step-up/容器加固及设计完善说明
- `NovaCRM_技术架构选型复核与开发决策_20261208.md`——TECH §1 选型逐项复核（保留/暂缓/不做）、设计→开发覆盖矩阵、双端共享层落地与 iOS/OpenAPI/采集等后续决策
- `NovaCRM_全局改进实施方案_20261209.md`——全局改进实施方案 v1.3（实现优先·分阶段）：文档承诺 vs 代码实现偏差、工程地基与可复现、前端栈对齐、AI 运行时纵深、数据/扩展/质量，含四轮复核勘误与既有决策翻转声明
- `NovaCRM_本地全功能部署模型与中间件选型方案_20261207.md`——RTX 5090 Laptop 24G + 64G 内存本地全功能部署选型：Qwen4-35B-A3B IQ3_XXS 主模型（256K 上下文）/6 类模型清单/引擎对比/CPU→GPU 迁移预算/中间件最新稳定版规划与落地实施清单
- `snapshots/`——评审时点的设计/实施文档原始快照;**权威版以 `docs/build/`、`docs/design/` 下持续维护版为准**(快照为评审时点状态,不随实施更新)
