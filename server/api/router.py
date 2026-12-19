"""路由注册（BUILD_ARCHITECTURE §3.1：api/ 只做路由与 DTO）。"""

from fastapi import APIRouter

from infra import llm_gateway
from modules.identity.service import is_flag_on

from . import tool_handlers  # I4 组装层：业务 handler 注入 ai Tool Registry（ai/ 不 import modules，G0-2 边界）
from .routes import (ai_diff, ai_gov, ai_hooks, ai_ops_config, ai_packages, ai_plan, ai_runs, ai_sessions, ai_skills, ai_skillify, ai_tasks, ai_workspaces, approval, auth, bid, bid_draft, files, health, crm_routes, tasks, org, flags, audit, inbox,
                     fields_flow, pool, brief, kb, copilot, group, i7_business, nl2sql, memory, extract,
                     draft_message, collection, ops_ai, insights_ai, delegation, quality_report,
                     mcp, mcp_server_admin, workflows, ui, voice, internal_eval, security, workflow_ptc,
                     reports, reviews, insight_gov)

tool_handlers.register_all()  # 启动即绑定；ToolSpec 契约漂移在 registry 内 fail-closed

# I6〔D44〕local_only 溢出断言的租户判定由组装层注入网关（infra 不 import 业务层，BUILD §4）：
# 此前断言只在 copilot/capture 两个调用点显式传参，招标抽取与语音纪要没传——仅本地租户的文本会被外发。
llm_gateway.set_flag_resolver(is_flag_on)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(crm_routes.router)
api_router.include_router(tasks.router)
api_router.include_router(org.router)
api_router.include_router(flags.router)
api_router.include_router(audit.router)
api_router.include_router(inbox.router)
api_router.include_router(fields_flow.router)
api_router.include_router(pool.router)
api_router.include_router(brief.router)
api_router.include_router(kb.router)
api_router.include_router(copilot.router)
api_router.include_router(ai_sessions.router)  # HM1 会话透明面：事件回放 + fork 分支
api_router.include_router(ai_plan.router)  # CC6 任务计划：只读计划 → 批准 → 执行 run
api_router.include_router(ai_runs.router)  # CC7 run 内问答：问题卡 + 回答恢复
api_router.include_router(ai_hooks.router)  # CC13 生命周期 Hook 配置（只启用已注册函数）
api_router.include_router(ai_diff.router)  # CC11 草稿逐词 diff 与 hunk 采纳
api_router.include_router(ai_packages.router)  # CC12 声明式技能包：市场/安装/回滚
api_router.include_router(ai_ops_config.router)  # CC15/CC19 端点治理与托管配置
api_router.include_router(ai_tasks.router)  # CC16 Agent 任务板（队列/认领/租约）
api_router.include_router(ai_skillify.router)  # CC17 技能自创建（草案预览，发布走 PR）
api_router.include_router(ai_workspaces.router)  # CC20 run 级草稿工作区（隔离/提升）
api_router.include_router(workflow_ptc.router)  # HM12 PTC 编排：draft→approve→run（默认关）
api_router.include_router(ai_gov.router)
api_router.include_router(ai_skills.router)  # W3 Skill 生命周期/租户 overlay（平台运营 + 租户管理员）
api_router.include_router(approval.router)
api_router.include_router(approval.commerce_router)
api_router.include_router(files.router)   # I6 统一上传闸门（AI_SECURITY §5.1）
api_router.include_router(bid.router)     # I6 投标域（P26-P34）
api_router.include_router(bid_draft.router)  # CC20 投标分册 AI 起草（草稿工作区隔离）
api_router.include_router(group.router)   # I7 集团域（P55/P57/P58/P60/P61/P63 + P14 撞单申请/集团查重）
api_router.include_router(i7_business.router)  # I7 P10 合并 / P22 轨迹 / P23-P25 目标绩效 / P35 报表 / P59 集团目标
api_router.include_router(nl2sql.router)       # I7 P36 AI 问数（A7）
api_router.include_router(memory.router)       # I7 记忆面板与抽取入口（MEMORY §6/§9）
api_router.include_router(extract.router)      # C-R05 文档结构化抽取与导入列映射（合同/发票/资质/业绩）
api_router.include_router(draft_message.router)  # C-R08 话术/邮件起草（发送人工〔R50〕）
api_router.include_router(collection.router)   # C-R09 采集管道三入口（P68/P69/P70）+情报/条款初筛
api_router.include_router(ops_ai.router)       # D-02 A9 运营 AI（配置审计/新人向导）
api_router.include_router(insights_ai.router)  # D-05 补全项五能力（审批流NL/评语/分群/归因/集团摘要）
api_router.include_router(delegation.router)   # D-06 多Agent委派（M0 hub，深度≤1，可回放）
api_router.include_router(quality_report.router)  # D-07 质量承诺 P46 + 平台运营视图（脱敏聚合）
api_router.include_router(internal_eval.router)   # 评测 dispatcher（内网服务账号 token，fail-closed）
api_router.include_router(mcp.router)             # V3-P1-7 MCP OAuth/Consent/健康
api_router.include_router(mcp_server_admin.router)  # P2-4 对外只读 MCP client 签发/吊销（W3 T39 子集）
api_router.include_router(workflows.router)        # V3-P1-4 租户 AI Action 工作流
api_router.include_router(ui.router)               # V3-P1-3 AG-UI 生成式 UI 协议
api_router.include_router(voice.router)            # V3-P2-1 语音 Agent
api_router.include_router(security.router)         # 平台安全基线：事件/出域/标识豁免/密钥登记
api_router.include_router(reports.router)          # AI_INSIGHT_GOVERNANCE：报告制品/复核/发布
api_router.include_router(reviews.router)         # AI_INSIGHT_GOVERNANCE：批量复核清单
api_router.include_router(insight_gov.router)      # AI_INSIGHT_GOVERNANCE：影响力/台账/provenance/manifest
