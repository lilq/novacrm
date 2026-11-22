"""路由注册（BUILD_ARCHITECTURE §3.1：api/ 只做路由与 DTO）。"""

from fastapi import APIRouter

from .routes import auth, health, crm_routes, tasks, org, flags, audit, inbox, fields_flow, pool, brief, kb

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
