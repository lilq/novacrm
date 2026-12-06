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


# ── A-05：M0 直接答疑（流式；WS 按 run_id 推 token 帧）──────────────────────
# 事件语义向 AG-UI 对齐（§2-21：传输不变、事件类型映射）：
#   ai.stream.begin  ≈ RUN_STARTED（携带 run_id）
#   ai.stream.delta  ≈ TEXT_MESSAGE_CONTENT（携带增量文本）
#   ai.stream.end    ≈ RUN_FINISHED（携带 status/error）
# 传输走既有 WS 通道（infra/events：Stream 24h 回放 + pub/sub 在线扇出），不引入新传输。

_pending_streams: set = set()  # 防 GC：请求返回后后台生成任务必须存活（asyncio.create_task 弱引用问题）


class CopilotChatBody(BaseModel):
    text: str = Field(min_length=2, max_length=5000, description="自然语言问题（直接答疑，不走工具提案）")
    context: dict | None = Field(default=None, description="页面上下文（透明拼入模型）")
    session_id: str | None = Field(default=None, max_length=64,
                                   description="多轮会话标识（缺省 default；仅同一 membership 可续接）")


@router.post("/copilot/chat", status_code=202)
async def copilot_chat(body: CopilotChatBody, session: AsyncSession = Depends(provide_session),
                       principal: PrincipalContext = Depends(require_principal)):
    """M0 直接答疑（A-05）：202 受理 + WS 按 run_id 推 ai.stream.* 帧。

    治理（kill switch/预算/路由）在受理时判定——失败同步返回 4xx；
    生成异步进行，首字与后续增量经 WS 送达（首字 P95 ≤3s 由 metrics 出数）。
    """
    import asyncio

    from .flags import is_flag_on

    if not await is_flag_on(principal.tenant_id, "ff_tools"):
        raise HTTPException(status_code=403, detail={"code": "COPILOT.DISABLED",
                                                     "message": "AI 工具助手未开启（ff_tools），请管理员在设置页开启"})
    from ai.gateway import KillSwitchActive
    from infra.events import publish_event

    require_serving = "local" if await is_flag_on(principal.tenant_id, "ff_local_only") else None

    # 受理期治理判定（先于任何输出帧）——提前拿到 run_id：生成器内部 new_id 与这里不同源，
    # 所以受理阶段先做「轻判定」（kill switch + 文本长度），重判定在生成器首帧前完成（治理先于首字不变）。
    from ai.gateway import check_kill_switch

    async def _flag_checker(t, key):
        return await is_flag_on(t, key)

    try:
        await check_kill_switch(_flag_checker, tenant_id=principal.tenant_id)
    except KillSwitchActive:
        raise HTTPException(status_code=503, detail={"code": "KILL.RUNNING",
                                                     "message": "AI 全局止血生效，所有 AI 入口暂停；业务读写不受影响"}) from None
    if len(body.text.strip()) < 2:
        raise HTTPException(status_code=422, detail={"code": "COMMON.INVALID", "errors": ["输入过短"]})

    # run_id 预生成：受理响应即可携带，客户端按它过滤 WS 帧（先于 _run 定义——静态检查要求定义先于闭包引用）
    from infra.snowflake import new_id

    _run_id = new_id()
    task: asyncio.Task | None = None

    async def _run() -> None:
        from ai.copilot import stream_chat_reply
        from infra.llm_gateway import LlmUnavailable

        await publish_event(principal.tenant_id, principal.user_id, "ai.stream.begin",
                            {"run_id": str(_run_id), "skill": "chat.assistant"})
        session_id = body.session_id or "default"
        try:
            # P1-1 工作记忆：读会话窗口 → 按 token 预算渲染（超预算的旧轮次已压缩/省略）
            from ai.routes_registry import ctx_window_for
            from ai.working_memory import load_session, render_context

            record = await load_session(principal.tenant_id, principal.membership_id, session_id)
            history = render_context(record, int(ctx_window_for("chat.assistant") * 0.25)) or None
            agen = stream_chat_reply(
                tenant_id=principal.tenant_id, user_id=principal.user_id,
                membership_id=principal.membership_id, permissions=principal.permissions,
                data_scope=principal.data_scope, caller_tokens=list(principal.caller_tokens),
                text=body.text, context=body.context, realname=principal.realname,
                require_serving=require_serving, run_id=_run_id, history=history,
            )
            answer_parts: list[str] = []
            async for ev in agen:
                if ev.get("final_meta"):
                    # 被回答引用的记忆才刷新使用/TTL（未被引用的召回不续命）
                    cited = [int(x) for x in (ev.get("cited_memory_ids") or []) if str(x).isdigit()]
                    if cited:
                        try:
                            from infra.db import tenant_session
                            from modules.memory.service import mark_cited

                            async with tenant_session(principal.tenant_id) as _s:
                                await mark_cited(_s, principal.tenant_id, cited)
                                await _s.commit()
                        except Exception as exc:  # noqa: BLE001 — 使用统计失败不影响已送达回答
                            from infra.log import get_logger

                            await get_logger("memory").awarning("memory mark_cited failed", error=str(exc))
                    # B-P0-1 答案层引用元数据帧（非 delta）：独立事件类型供来源面板渲染；
                    # 此前误入 delta 通道 → ev["delta"] KeyError → 生成器被 GC 关闭 → run 记 interrupted
                    await publish_event(principal.tenant_id, principal.user_id, "ai.stream.meta",
                                        {"run_id": str(ev["run_id"]),
                                         "citations": ev.get("citations") or [],
                                         "memory_citations": ev.get("memory_citations") or [],
                                         "trace_id": ev.get("trace_id")})
                    continue
                answer_parts.append(str(ev.get("delta") or ""))
                await publish_event(principal.tenant_id, principal.user_id, "ai.stream.delta",
                                    {"run_id": str(ev["run_id"]), "delta": ev["delta"]})
            await publish_event(principal.tenant_id, principal.user_id, "ai.stream.end",
                                {"run_id": str(_run_id), "status": "ok"})
            from ai.working_memory import append_turn

            await append_turn(principal.tenant_id, principal.membership_id, session_id,
                              user_text=body.text, assistant_text="".join(answer_parts))
            # P0-1：聊天答疑成功后把成员原话投递到记忆抽取 outbox（提问式文本/无锚点不触发）
            from api.memory_jobs import emit_chat_extract_event

            await emit_chat_extract_event(tenant_id=principal.tenant_id, user_id=principal.user_id,
                                          membership_id=principal.membership_id, text=body.text,
                                          context=body.context, chat_run_id=_run_id)
        except LlmUnavailable as exc:
            await publish_event(principal.tenant_id, principal.user_id, "ai.stream.end",
                                {"run_id": str(_run_id), "status": "error", "error": str(exc)[:200]})
        except Exception as exc:
            await publish_event(principal.tenant_id, principal.user_id, "ai.stream.end",
                                {"run_id": str(_run_id), "status": "error", "error": str(exc)[:200]})
        finally:
            _pending_streams.discard(task)

    task = asyncio.create_task(_run())
    _pending_streams.add(task)
    await session.commit()
    return {"code": "OK", "data": {"run_id": str(_run_id), "skill": "chat.assistant",
                                   "session_id": body.session_id or "default",
                                   "ws_hint": "订阅 ws://…/ws 并按 type=ai.stream.* 且 run_id 过滤"}}
