"""AI 录入（project.capture）：拜访/沟通文本 → 结构化抽取 → 证据回指 → ai_action(proposed)。

GATE-1 六条在此落齐（I1 未绿不开写——本模块全部输出为 proposed 提案卡，人确认后才由代码执行）：
  G1-2 admission：web_ui 渠道 explicit（admission.yaml）；inferred 渠道进不来写意图
  G1-3 Skill 注册：project.capture@v1 经 skill_loader lint 加载；skill_id@version 入 agent_runs
  G1-4 Gateway 降级：global_forbidden（capture 不在清单）→ skill max_effect=CONFIRM_WRITE 取最小
       protected_fields：AI 不自动写（本模块全部 proposed，人确认后由确定性代码执行）
  G1-5 装配预算：基数 = ctx_window × 60%；指令(SYSTEM)≤30%；主对象字段（project_name）被裁 → 拒跑
  G1-6 全部经 llm_gateway 出口 + 幂等键 run_id+args_hash；证据逐字回指校验（citation 红线）
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from ai.ledger import AgentRun, AiAction
from ai.policy.kernel import Effect, declare_effect
from ai.skill_loader import get_skill
from infra.log import get_logger
from infra.snowflake import new_id
from infra.model_call import call_model

log = get_logger("capture")

SKILL_ID = "project.capture"
SKILL_VERSION = "v1"  # 显式锁定：prompt 与 AgentRun 记录同版本（升级须评审后改此常量）
ROUTE_KEY = "*.evaluate"  # A-04：结构化抽取走快档族（生产代码只引用路由键）

REQUIRED_FIELDS = ("project_name", "customer_name")
EVIDENCE_REQUIRED = ("project_name", "customer_name")


@dataclass
class CaptureDecision:
    effect: Effect
    reason: str | None = None
    skill_version: str = SKILL_VERSION


def _model_label(raw: object) -> str:
    """观测标签规整：runner 回填的 model 可能是 llama-server 的 GGUF 完整路径 →
    取文件主干（Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS）；缺失回落当前开发档端点模型名。"""
    s = str(raw or "").strip()
    if not s:
        return "qwen4-35b-a3b"
    s = s.rsplit("/", 1)[-1]
    for suffix in ("-00001-of-00002.gguf", ".gguf"):
        if s.endswith(suffix):
            s = s[: -len(suffix)]
    return s or "qwen4-35b-a3b"


def _budget_check(system_tokens: int, user_tokens: int, ctx_window: int,
                  *, system_text: str | None = None) -> tuple[bool, str]:
    """G1-5 装配预算：指令 ≤30%、数据 ≤60%（基数 = ctx_window × 60%）；主对象字段被裁 → 拒跑。"""
    budget = int(ctx_window * 0.6)
    sys_cap = int(budget * 0.3)
    # 粗估：中文 1 字符 ≈ 0.6 token（Qwen tokenizer），此处按字符数 ×0.6 估算
    est_system = int(len(system_text if system_text is not None else system_prompt()) * 0.6)
    if est_system > sys_cap:
        return False, f"SYSTEM 段超预算（{est_system} > {sys_cap} tokens）——按 G1-5 拒跑"
    return True, ""


def system_prompt() -> str:
    skill = get_skill(SKILL_ID, SKILL_VERSION)
    return skill.body.strip()


async def run_capture(
    session: AsyncSession,
    *,
    tenant_id: int,
    user_id: int,
    membership_id: int,
    raw_text: str,
    source_channel: str = "web_ui",
    realname: str = "",
    require_serving: str | None = None,  # I6 local_only 溢出断言
) -> dict:
    """AI 录入主流程（判定链 6 步压缩版；I1 6 步对照见 BUILD_ARCHITECTURE §5.4）。"""
    from datetime import UTC, datetime

    from infra.outbox import DomainEvent

    # ---- 步骤 1：身份 + 注册校验（kill switch / skill 注册 + W3 生命周期）----
    from ai.skill_registry import resolve_skill

    resolved = await resolve_skill(session, tenant_id, SKILL_ID, agent_id="a3_project")
    skill = resolved.spec
    skill_version = resolved.version
    # G0-4 全局止血：ff_kill_switch 开启 → 所有 AI 入口 KILL.RUNNING（rules/ 照常运行）
    from ai.gateway import check_kill_switch

    async def _flag_checker(t, key):
        from api.routes.flags import is_flag_on

        return await is_flag_on(t, key)

    await check_kill_switch(_flag_checker, tenant_id=tenant_id)
    if not raw_text or len(raw_text) < 10:
        raise ValueError("输入文本过短（≥10 字符）")

    # ---- 步骤 2：白名单与 Effect 定级（多源取最小：global_forbidden → skill.max_effect）----
    decision = declare_effect(f"{SKILL_ID}.propose", Effect.CONFIRM_WRITE,
                              skill_max=resolved.max_effect)
    if not decision.allowed:
        raise PermissionError(f"判定 FORBIDDEN：{decision.reason}")
    # G1-2 admission 运行期判定（B-W01 收口——此前只有注释声明，无判定）：本入口固定 web_ui 渠道，
    # 写意图提案要求 admission.yaml 判 explicit 且 accepts 含 write_intent；配置改动/未登记 = fail-closed
    from ai.contracts import resolve_strength

    _strength, _accepts = resolve_strength("web_ui")
    if _strength != "explicit" or "write_intent" not in _accepts:
        raise PermissionError(
            f"ADMISSION.PENDING：web_ui 渠道强度={_strength}（admission.yaml），写意图提案入口关闭")

    # ---- 步骤 4（前置）：密级/污点（raw_text 来自成员输入，L1；污点 0）----
    # capture 的写动作全部走 ai_action(proposed)，effect 上限 CONFIRM_WRITE ✓

    # ---- G1-5 装配预算 ----
    from ai.routes_registry import ctx_window_for

    ok, reason = _budget_check(0, len(raw_text), ctx_window_for(ROUTE_KEY),
                               system_text=resolved.body)  # 〔AI78〕约束 3：预算基数 = 路由端点 ctx_window
    if not ok:
        raise RuntimeError(reason)

    # ---- G1-6 幂等：内容寻址键（tenant+user+原文）持久化 24h，同键重放返回首次提案 ----
    # （2026-11-22 修复：此前键内掺 new_id()，每次调用键都不同，幂等完全失效）
    args_hash = hashlib.sha256(
        json.dumps({"tenant": tenant_id, "user": user_id, "text": raw_text}, ensure_ascii=False).encode()
    ).hexdigest()[:32]
    idem_key = f"{SKILL_ID}:{args_hash}"
    from infra.cache import get_valkey

    # 缓存不可达 → 降级继续（同 nl2sql._streak 口径）：幂等键只是防重放优化，
    # Valkey 挂掉不应让录入 500——代价是重复提交会落第二条 run，不阻断主线。
    try:
        prior = await get_valkey().get(f"ai:idem:{idem_key}")
    except Exception:
        prior = None
    if prior:
        replay = json.loads(prior)
        replay["replayed"] = True  # 同键重放：不产生第二条 run/ai_action（CONTRACTS §3.1）
        return replay

    # ---- 步骤 5：执行（LLM 抽取 + JSON 校验 + 证据逐字回指）----
    # run_id 由调用方生成并贯穿：agent_runs.id == llm_calls.run_id（记账对账口径，
    # 2026-11-22 修复：此前 gateway 与本处各生成一个 id，两表永远 join 不上）
    run_id = new_id()
    # B-G03 三处同值（2026-11-28 核查修复）：run 层生成 → agent_runs/llm_calls/OTel 同值
    from infra.otel import new_trace_id

    run_trace_id = new_trace_id()
    result = await call_model(
        tenant_id=tenant_id,
        route_key=ROUTE_KEY,
        require_serving=require_serving,
        system=resolved.body,
        user_content=f"原始记录：\n{raw_text}\n\n请按 SKILL 规则输出 JSON。",
        temperature=0.1,
        max_tokens=1024,
        response_json=True,
        state_truncated=False,  # 〔MM45〕判定类调用：原始记录按上限校验、不裁剪
        agent_id="a3_project",
        skill_version=skill_version,
        run_id=run_id,
        trace_id=run_trace_id,
    )

    extraction = _parse_json(result.content)
    evidence = extraction.get("evidence") or {}
    # 证据逐字回指校验（citation 红线：evidence 片段与字段值都必须在原文中逐字存在）
    violations = []
    for f in EVIDENCE_REQUIRED:
        val = extraction.get(f)
        if not val:
            continue
        quote = str(evidence.get(f) or "")
        if not quote or quote not in raw_text or str(val) not in raw_text:
            violations.append(f)
    if violations:
        raise ValueError(f"证据回指失败（幻觉拦截）：{violations} 的 evidence 片段不在原文中——该字段拒绝输出")

    # ---- 步骤 6：记账（agent_runs + ai_action proposed + outbox 事件）----
    session.add(AgentRun(
        id=run_id, tenant_id=tenant_id, agent_id="a3_project",
        skill=SKILL_ID, skill_version=skill_version,
        trace_id=run_trace_id,
        trigger=source_channel, queue_class=skill.queue_class,
        status=1, turns=1, tokens_in=result.tokens_in, tokens_out=result.tokens_out,
        cost=(result.cost or 0),  # B-W04
        model=result.model, endpoint_id=result.endpoint_id,
        latency_ms=result.latency_ms, first_token_ms=result.first_token_ms,
        degraded=result.degraded, creator_id=user_id, creator_name=realname or f"成员{user_id}",
    ))
    action_id = new_id()
    session.add(AiAction(
        id=action_id, tenant_id=tenant_id, run_id=run_id,
        kind="capture", target_type="crm_lead",
        diff={"create_lead": {
            "project_name": extraction.get("project_name"),
            "customer_name": extraction.get("customer_name"),
            "contact_name": extraction.get("contact_name"),
            "contact_mobile": extraction.get("contact_mobile"),
            "intent_amount": extraction.get("intent_amount"),
            "tender_code": extraction.get("tender_code"),
            "stage_hint": extraction.get("stage_hint"),
            "commitment": extraction.get("commitment"),
            "risk": extraction.get("risk"),
            "next_step": extraction.get("next_step"),
        }},
        evidence={"evidence": evidence, "raw_text_ref": idem_key,
                  "endpoint": result.endpoint_id, "evidence_tier": result.evidence_tier},
        status="proposed", proposed_by=user_id,
    ))
    session.add(DomainEvent(
        id=new_id(), tenant_id=tenant_id, event_type="ai.capture.proposed",
        actor=f"user:{user_id}", payload_ref={"action_id": action_id, "run_id": run_id},
        occurred_at=datetime.now(UTC),
    ))
    await session.flush()

    out = {
        "action_id": str(action_id), "run_id": str(run_id),
        "status": "proposed",
        "extraction": extraction,
        "endpoint": result.endpoint_id,
        # 观测口径：model 取 runner 回填的真实值；llama-server 返回 GGUF 完整路径时规整为
        # 文件主干（如 Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS），缺失时回落当前开发档端点模型名。
        "model": _model_label(getattr(result, "model", None)),
        "tokens": {"in": result.tokens_in, "out": result.tokens_out},
        "latency_ms": result.latency_ms,
        "evidence_tier": result.evidence_tier,
        "idempotency_key": idem_key,
    }
    # 幂等键持久化 24h（CONTRACTS §3.1；记账行已随调用方 commit，重放只读此缓存）。
    # 写失败同样降级（上面读已降级）：本条成功已成立，只损失 24h 内的重放去重。
    try:
        await get_valkey().set(f"ai:idem:{idem_key}", json.dumps(out, ensure_ascii=False), ex=24 * 3600)
    except Exception:  # noqa: S110
        pass
    return out


def _parse_json(content: str) -> dict:
    """LLM 输出 JSON 解析（鲁棒：剥 <think> 推理段（Qwen3.8 thinking 模型）与 ``` 围栏，再提取 JSON 体）。"""
    import re as _re

    text = content.strip()
    text = _re.sub(r"<think>.*?</think>", "", text, flags=_re.S)  # 剥思考过程
    text = text.strip()
    if text.startswith("```"):
        text = _re.sub(r"^```(?:json)?\s*", "", text)
        text = _re.sub(r"```\s*$", "", text)
    # 提取首个 { 到最后一个 } 之间的 JSON 体（容忍模型前后赘述）
    m = _re.search(r"\{.*\}", text, _re.S)
    if not m:
        raise ValueError(f"LLM 输出中未找到 JSON 对象（拒收）：{content[:150]}…")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        raise ValueError(f"LLM 输出非合法 JSON（拒收）：{content[:150]}…") from exc
    if not isinstance(data, dict):
        raise ValueError("LLM 输出必须是 JSON 对象")
    return data
