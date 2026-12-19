"""Feature flag 路由：全局止血开关（G0-4）+ 开关查询。

G0-4 机检口径：全局键 `ff_kill_switch` 开启后，所有 AI 入口返回 KILL.RUNNING；
业务读写不受影响（rules/ 照常运行——PRD 原则 12 出口判据）。
I0 还没有 AI 入口，本路由提供开关读写与状态查询（I1 起 ai gateway 消费）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.cache import get_valkey
from infra.db import provide_session
from infra.snowflake import new_id
from modules.identity.models import SysFeatureFlag
from modules.identity.service import PrincipalContext
from modules.identity.service import is_flag_on as _is_flag_on
from ..deps import actor_of, require_principal

router = APIRouter(prefix="/flags", tags=["flags"])

# 附录 D：I0 需要的 flag（ff_* 清单的 I0 子集；其余随迭代登记）
I0_FLAG_KEYS = [
    "ff_egress_deny",
    "ff_contract_ci",
    "ff_global_forbidden",
    "ff_kill_switch",
    "ff_org_roles",
    "ff_mobile_app",
    "ff_migration",
    "ff_pool_rules",  # I2 公海（附录 D；默认关闭，演示时开启）
    "ff_daily_brief",  # I2 每日简报（工作台 P01 增强）
    "ff_rag",  # I3 知识问答（附录 D；默认关闭）
    "ff_ai_capture",  # I2/C 轨 AI 录入/抽取/起草/采集（capture、extract、draft-message、collection）
    "ff_tools",  # I4 工具化 Copilot（附录 D；默认关闭——M0 写意图只产提案卡）
    "ff_observe_shadow",  # I5 GATE-2：observe 影子档记录（默认开——写意图判定链留痕零副作用）
    "ff_commerce",  # I5 商务基础页（合同/回款/发票；默认关）
    "ff_auto_write",  # I5 AUTO_WRITE（默认关；开启时机检 GATE-2 observe 窗口——未跑满 403 GATE2.NOT_SATISFIED 留痕）
    "ff_bid",  # I6 投标行业包（P26-P34；投标双角色随包启用——PRD §3.1；默认关）
    "ff_asr",  # I6 语音转写（拜访/会议纪要；默认关——云 ASR 需租户显式开启，AI_DESIGN §8.1）
    "ff_group",  # I7 集团账户/集团视图/撞单仲裁（附录 D；默认关）
    "ff_nl2sql",  # I7 AI 问数（附录 D；默认关）
    "ff_memory",  # I7 记忆读写（附录 D；默认关；地基 DDL/RLS 不受本 flag 控制）
    "ff_local_only",  # I6 仅本地租户（GATE-2 第 4 条 /〔D44〕：本地池打满只排队/拒新，禁止溢出云端；BYOK 不豁免）
    # 阶段 3.4：runner 三态开关（off/shadow/on）。不属止血/自动执行类 → 不进 step-up 清单；
    # 平台级默认开只能走 Alembic 数据迁移（本 API 对 scope=platform 一律 403），
    # 租户级显式回退/白名单在 canary 阶段通过本键操作。影子写入另由 ai_runner_shadow_pair 留痕。
    "ff_runner_pydantic",  # Pydantic AI runner：off | shadow | on（ADR-054）
    "ff_run_event_log",  # run 事件流三态：off | shadow | on（ADR-056；on 门槛 = 影子对账 7 天偏差 0）
    "ff_session_event_log",  # HM1 会话事件流三态：off | shadow | on（on 门槛 = shadow diff 率 <1% ×7 天）
    "ff_session_compact_summarize",  # HM10 LLM 压缩三态：off | shadow | on（默认 off；G3 摘要质量门后才可 on）
    "ff_workflow_ptc",  # HM12 PTC 编排（默认关：draft→approve→run 三段，子调用走 ToolRegistry 全治理）
    # AI_INSIGHT_GOVERNANCE_DESIGN（洞察与报告治理）：全部默认关，按波次灰度
    "ff_report_artifact",  # 报告制品：off 旧路径 / shadow 双写 / on 读新
    "ff_ranking_v2",  # 可解释排序：off 旧顺序 / shadow 只记录 / on 生效
    "ff_prefilter",  # 采集分层预筛：off / shadow 只记录 / on 生效
    "ff_taxonomy_v2",  # 业务分类体系 v2（默认关）
    "ff_batch_review",  # 批量复核清单（默认关）
    "ff_report_publish",  # 报告外发治理（默认关）
    "ff_contact_influence",  # 联系人影响力/决策链（默认关）
    "ff_collab_metrics",  # 人机协作度量（默认关）
    "ff_decision_ledger",  # 人工改判台账（默认关）
    "ff_agent_manifest",  # 租户 Agent 入职文档（默认关）
    "ff_skill_catalog",  # CC1 渐进披露/工具检索三态（off|shadow|on）
    "ff_tool_result_governor",  # CC2 工具结果治理三态（4k 预览/落盘/TTL）
    "ff_session_index",  # CC9 会话索引/搜索/标题三态
    "ff_context_compact",  # CC3 运行期压缩三态
    "ff_tool_parallel",  # CC5 只读工具并发调度三态（off 串行 / shadow 只算分组 / on 并发）
    "ff_denial_budget",  # CC8 拒设计数提醒与熔断（off 关闭计数）
    "ff_plan_mode",  # CC6 任务计划模式（只读探索 → 计划 → 批量批准）
    "ff_ask_user",  # CC7 run 内提问（ask_user 工具与问答卡）
    "ff_tool_ui_contract",  # CC10 工具 UI 呈现契约（双端 ToolCard）
    "ff_lifecycle_hooks",  # CC13 生命周期 Hook（PRE/POST_TOOL、计划、报告发布）
    "ff_cac_assembler",  # CC4 统一上下文装配（off|shadow|on）
    "ff_word_diff",  # CC11 草稿逐词 diff 与 hunk 采纳
    "ff_skill_packages",  # CC12 声明式技能包（市场/安装/准入）
    "ff_package_only",  # CC12 企业策略：仅允许平台批准包（禁止租户自建/覆写技能）
    "ff_mcp_resources",  # CC14 MCP resources/prompts 按需读取（off 回 mcp.call 试点）
    "ff_endpoint_ops",  # CC15 端点预设/测速/配置快照
    "ff_managed_config",  # CC19 托管配置签名快照与回滚
    "ff_agent_task_board",  # CC16 Agent 任务板（主动认领/租约）
    "ff_skillify",  # CC17 从成功 run 沉淀技能草案
    "ff_memory_autoconsolidate",  # CC18 记忆自动抽取/后台固化
    "ff_draft_workspace",  # CC20 run 级草稿工作区隔离
]

# 三态开关闭集（off/shadow/on 校验用；ff_runner_* 前缀 + 会话域三态键 + 洞察治理三态键）
TRISTATE_FLAG_KEYS = {"ff_runner_pydantic", "ff_run_event_log",
                      "ff_session_event_log", "ff_session_compact_summarize",
                      "ff_report_artifact", "ff_ranking_v2", "ff_prefilter",
                      "ff_skill_catalog", "ff_tool_result_governor", "ff_session_index",
                      "ff_context_compact", "ff_tool_parallel", "ff_plan_mode", "ff_ask_user",
                      "ff_mcp_resources", "ff_cac_assembler"}


async def assert_auto_write_gate(session, tenant_id: int, actor: tuple[int, str]) -> None:
    """ff_auto_write 开启前的 GATE-2 机检（G2-1）：m0_copilot observe 窗口未跑满即拒并留痕。"""
    from ai.plan_service import observe_window_satisfied
    from modules.identity.models import SysAuditLog

    info = await observe_window_satisfied(session, tenant_id, "m0_copilot", None)
    if not info["satisfied"]:
        session.add(SysAuditLog(
            id=new_id(), tenant_id=tenant_id, category="AI", actor_type=1,
            actor_id=actor[0], actor_name=actor[1], action="gate2.reject",
            target_type="ai_agent", target_id="m0_copilot",
            before={"window": info, "flag": "ff_auto_write"},
            after={"reason": "observe window not satisfied"},
        ))
        await session.commit()
        raise HTTPException(status_code=403, detail={
            "code": "GATE2.NOT_SATISFIED",
            "message": f"GATE-2 未达成：observe 窗口未跑满（{info['rule']}，当前 {info['count']} 次 / "
                       f"{info['span_days']} 天）——先以 observe 档运行至窗口达成（G2-1）"})


async def is_flag_on(tenant_id: int | None, flag_key: str) -> bool:
    """开关查询（实现 I6 起下沉到身份域；此处保留同名再导出——全仓 `from .flags import is_flag_on` 不变）。"""
    return await _is_flag_on(tenant_id, flag_key)


async def is_flag_value(tenant_id: int | None, flag_key: str) -> bool | str | None:
    """三态开关原始值（ai/ 不得 import modules，经本组装层再导出；CC4 装配器模式判定用）。"""
    from modules.identity.service import is_flag_value as _is_flag_value

    return await _is_flag_value(tenant_id, flag_key)


@router.get("")
async def list_flags(principal: PrincipalContext = Depends(require_principal), session: AsyncSession = Depends(provide_session)):
    rows = (await session.execute(select(SysFeatureFlag).where(SysFeatureFlag.flag_key.in_(I0_FLAG_KEYS)))).scalars().all()
    by_key = {}
    for r in rows:
        if r.tenant_id is None or r.tenant_id == principal.tenant_id:
            by_key.setdefault(r.flag_key, []).append({
                "tenant_id": r.tenant_id, "enabled": r.enabled, "value": r.value,
            })
    return {"code": "OK", "data": {k: by_key.get(k, []) for k in I0_FLAG_KEYS}}


class FlagUpdate(BaseModel):
    flag_key: str
    enabled: bool
    # 值型开关载体（阶段 3.4）：runner 三态 off/shadow/on 落 value 列；
    # 不传则保留原值，兼容「只切 enabled」的旧调用方。
    value: str | None = None
    scope: str = "tenant"  # tenant（默认，租户级）/ platform（平台级；P65 平台运营前仅 dev 演示用）


@router.post("/set")
async def set_flag(body: FlagUpdate, request: Request,
                   x_mfa_code: str | None = Header(default=None, alias="X-MFA-Code"),
                   principal: PrincipalContext = Depends(require_principal),
                   session: AsyncSession = Depends(provide_session)):
    """设置开关（2026-11-22 修复：此前一律写平台级行——租户管理员可影响全平台，越权面）。

    scope=tenant（默认）：写本租户行，只影响本租户；scope=platform：写 NULL 行（平台运营域，
    生产环境应归属 P65 平台运营后台的独立登录域，当前 dev 演示保留）。两层任一开启即生效。

    SECURITY §3.2：止血与自动执行开关属敏感动作，要求 5 分钟内 step-up（或本次提交 TOTP）。
    """
    if body.flag_key in ("ff_kill_switch", "ff_auto_write"):
        from ..deps import require_step_up

        await require_step_up(x_mfa_code=x_mfa_code,
                              authorization=request.headers.get("authorization"),
                              session=session, principal=principal)
    if principal.data_scope != 3 and "tenant_admin" not in principal.roles:
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED", "reason": "仅租户管理员可操作开关"})
    if body.value is not None and (body.flag_key.startswith("ff_runner_") or body.flag_key in TRISTATE_FLAG_KEYS) and body.value not in ("off", "shadow", "on"):
        raise HTTPException(status_code=400, detail={
            "code": "COMMON.INVALID", "reason": "三态开关只接受 off / shadow / on"})
    if body.scope == "platform":
        # I7 RLS：平台级行（tenant_id IS NULL）对租户上下文只读——平台级开关归 P65 平台运营后台（I8）
        raise HTTPException(status_code=403, detail={"code": "PERM.DENIED",
                                                     "reason": "平台级开关归平台运营后台（I8），租户侧只可设置本租户开关"})
    scope_tenant_id = principal.tenant_id
    # GATE-2 机检：开启 AUTO_WRITE 前 observe 窗口必须跑满（G2-1；未绿 403 留痕——门禁不是范围删减）
    if body.flag_key == "ff_auto_write" and body.enabled and scope_tenant_id is not None:
        await assert_auto_write_gate(session, scope_tenant_id, actor_of(principal))
    row = (await session.execute(select(SysFeatureFlag).where(
        SysFeatureFlag.flag_key == body.flag_key,
        SysFeatureFlag.tenant_id.is_(None) if scope_tenant_id is None else SysFeatureFlag.tenant_id == scope_tenant_id,
    ))).scalar_one_or_none()
    if row is None:
        row = SysFeatureFlag(id=new_id(), tenant_id=scope_tenant_id, flag_key=body.flag_key,
                             enabled=body.enabled, value=body.value)
        session.add(row)
    else:
        row.enabled = body.enabled
        if body.value is not None:
            row.value = body.value
    await session.commit()
    await get_valkey().delete(f"flag:None:{body.flag_key}")
    await get_valkey().delete(f"flag:{principal.tenant_id}:{body.flag_key}")
    return {"code": "OK", "data": {"flag_key": body.flag_key, "enabled": body.enabled,
                                   "value": body.value, "scope": body.scope}}
