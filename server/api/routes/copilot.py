"""I4 Copilot 路由：POST /ai/copilot（自由文本 → M0 意图路由 → 提案卡）+ GET /ai/tools（工具透明面）。

门控：ff_tools（默认关闭，附录 D）；止血 503 KILL.RUNNING；提案确认后走确定性 handler
（ai_action_confirm 的 kind=copilot 分支，见 crm_routes）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ai.tools.registry import get_registry
from infra.db import provide_session
from modules.identity.service import PrincipalContext

from ..deps import require_principal

router = APIRouter(prefix="/ai", tags=["copilot"])


class CopilotBody(BaseModel):
    text: str = Field(min_length=10, max_length=5000, description="自然语言诉求（建任务/写跟进/补全要素）")
    context: dict | None = Field(default=None, description="页面上下文：{opp_id, activity_type, activity_type_id}（AI_DESIGN §4.1 带上下文入口）")


@router.post("/copilot", status_code=201)
async def copilot_propose(body: CopilotBody, session: AsyncSession = Depends(provide_session),
                          principal: PrincipalContext = Depends(require_principal)):
    """M0 Copilot 入口（ff_tools 门控）。返回 proposals/restricted/clarify 三段，全部可回放。"""
    from .flags import is_flag_on

    if not await is_flag_on(principal.tenant_id, "ff_tools"):
        raise HTTPException(status_code=403, detail={"code": "COPILOT.DISABLED",
                                                     "message": "AI 工具助手未开启（ff_tools），请管理员在设置页开启"})
    from ai.gateway import KillSwitchActive
    from infra.llm_gateway import LocalPoolFull

    try:
        result = await run_copilot_safe(session, principal, body)
    except KillSwitchActive as exc:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效，所有 AI 入口暂停；业务读写不受影响"}) from exc
    except LocalPoolFull as exc:
        # 〔D44〕本地池打满：interactive 保 3s 首字——按档拒新任务（排队重试由客户端退避），绝不溢出云端
        raise HTTPException(status_code=429, detail={"code": "QUEUE.FULL", "message": str(exc)},
                             headers={"Retry-After": "30"}) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail={"code": "EFFECT.FORBIDDEN", "reason": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": [str(exc)]}) from exc
    except RuntimeError as exc:  # 装配预算拒跑（G1-5）：可解释 422，不裸 500
        raise HTTPException(status_code=422, detail={"code": "CONTEXT.BUDGET_REJECTED", "errors": [str(exc)]}) from exc
    await session.commit()
    return {"code": "OK", "data": result}


async def run_copilot_safe(session: AsyncSession, principal: PrincipalContext, body: CopilotBody) -> dict:
    from ai.copilot import run_copilot
    from .flags import is_flag_on

    # I6 〔D44〕local_only 溢出断言：仅本地租户（ff_local_only）→ 网关只允许 serving=local 端点
    require_serving = "local" if await is_flag_on(principal.tenant_id, "ff_local_only") else None
    return await run_copilot(
        session, tenant_id=principal.tenant_id, user_id=principal.user_id,
        membership_id=principal.membership_id, permissions=principal.permissions,
        data_scope=principal.data_scope, caller_tokens=list(principal.caller_tokens),
        text=body.text, context=body.context, source_channel="web_ui", realname=principal.realname,
        require_serving=require_serving,
    )


@router.get("/tools")
async def list_tools(principal: PrincipalContext = Depends(require_principal)):
    """工具注册表透明面（P41 名册/审计用）：ToolSpec 视图 + 本人权限交集标注。"""
    from ai.policy.rbac import has as rbac_has

    specs = get_registry().list_specs()
    for s in specs:
        s["available_to_me"] = bool(s["handler_bound"]) and rbac_has(principal.permissions, s["required_permission"])
    return {"code": "OK", "data": specs}
