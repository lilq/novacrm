# Hi, I'm lilq

I build AI systems that actually ship — multi-agent orchestration, governance, and evaluation, end to end.

我专注一件事：把「多 Agent 系统」从概念做成可运行、可治理、可评测的产品。

## 代表项目

### 1. [NovaCRM](https://github.com/lilq/novacrm) · AI-First 多租户 CRM（主力自研）

一组有岗位、有记忆、有工具、有 KPI 的数字员工 Agent，自治运行「线索 → 立项 → 投标 → 合同 → 回款」全流程。8.8 万行代码、470+ 测试、11 份设计文档（15 轮评审）、G1–G4 评测门禁阻断发布。

`Python` `FastAPI` `React 19` `React Native` `PostgreSQL/pgvector` `Langfuse` `MCP`

- 文档站：[lilq.github.io/novacrm](https://lilq.github.io/novacrm/) · Release：[v0.1.0](https://github.com/lilq/novacrm/releases/tag/v0.1.0)
- 重点看：权限四源交集 + 密级/污点两闸、模型提议/代码决定/证据留痕、红线对抗集归零即阻断

### 2. [ontology-fde](https://github.com/lilq/ontology-fde) · 企业本体论 FDE 实践（fork，用于研读与本地改造）

《企业本体论：人人都是 FDE》配套项目：跟着云帆退款案例练本体建模、业务规则、Agent 权限、评估与交接。

`本体建模` `业务规则` `Agent 权限` `Eval`

### 3. [flowERP](https://github.com/lilq/flowERP) · FDE 的 ERP 落地实例（fork，研读用）

CodexFDE 的 ERP 场景实例，用来看「本体 + Agent」在企业业务系统里怎么落地。

`ERP` `业务流程` `FDE 交付`

## 关注方向

- **AI 系统架构**：多 Agent 编排、上下文与记忆分层、工具调用与 MCP、灰度与降级
- **AI 治理与评测**：权限模型、审计证据链、提示注入与越权对抗集、LLM judge 校准
- **AI 落地交付（FDE）**：从 PRD 到可演示闭环，3 分钟能跑通、10 分钟能验证质量

## 技术栈

`Python` `FastAPI` `Pydantic v2` `SQLAlchemy 2` `PostgreSQL` `pgvector` `Valkey` `Taskiq`
`TypeScript` `React 19` `React Native` `Vite` `shadcn/ui` `OpenTelemetry` `Docker Compose`

## 联系

📧 lileiqiang-123@163.com

> 欢迎技术交流、项目合作与岗位机会；架构走读或现场演示，邮件约时间。
