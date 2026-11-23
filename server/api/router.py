"""路由注册（BUILD_ARCHITECTURE §3.1：api/ 只做路由与 DTO）。"""

from fastapi import APIRouter

from infra import llm_gateway
from modules.identity.service import is_flag_on

from . import tool_handlers  # I4 组装层：业务 handler 注入 ai Tool Registry（ai/ 不 import modules，G0-2 边界）
from .routes import ai_gov, approval, auth, bid, files, health, crm_routes, tasks, org, flags, audit, inbox, fields_flow, pool, brief, kb, copilot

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
api_router.include_router(ai_gov.router)
api_router.include_router(approval.router)
api_router.include_router(approval.commerce_router)
api_router.include_router(files.router)   # I6 统一上传闸门（AI_SECURITY §5.1）
api_router.include_router(bid.router)     # I6 投标域（P26-P34）
