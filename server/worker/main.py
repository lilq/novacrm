"""Taskiq worker 入口（TECH 〔T60〕：Taskiq + taskiq-redis 连 Valkey；OPS §1.2 队列分档）。

启动：
- 交互 worker：`taskiq worker worker.main:broker`（队列 taskiq——规则作业/Plan 等轻任务）
- file-worker：`taskiq worker worker.main:file_broker`（队列 file-worker——外部文件解析隔离）

为什么要两个 broker 实例：taskiq 0.13 没有「标签→队列」路由，队列由 broker 实例的 queue_name
决定。I6 批次 1–3 只在 compose 里注入了 TASKIQ_QUEUE=file-worker，但没有任何代码消费它——
两个容器监听同一队列，解析任务会落到交互 worker 上，「解析隔离」名存实亡（I6 全量测试发现）。
SECURITY §5.1 步骤 6：外部文件的解析（OCR/文档/音频）只在 egress-deny 的 file-worker 内跑，
与 api 进程隔离；解析超时与内存上限见 PARSE_TIMEOUT_S 与 compose 的 ulimits。
"""

from __future__ import annotations

import asyncio

from taskiq_redis import ListQueueBroker

from infra import llm_gateway

# 阶段 3.4：runner 三态开关的读取器在启动时注入（`ai/` 不能 import `modules/*`，分层红线）。
# 精简环境缺模块时回落 NOVA_RUNNER_BACKEND，只捕 ImportError，不吞其它异常。
try:  # pragma: no cover - 装配代码
    from infra.model_call import configure_flag_reader
    from modules.identity.service import is_flag_value as _is_flag_value

    # 三态开关需要原始值（off/shadow/on）；is_flag_on 的布尔合并会让租户无法回退
    configure_flag_reader(_is_flag_value)
except ImportError:  # pragma: no cover
    pass
from infra.config import get_settings
from modules.identity.service import is_flag_on

FILE_QUEUE = "file-worker"
PARSE_TIMEOUT_S = 600       # 单个解析类任务时长上限（防解析型 DoS）
POOL_WAIT_S = 600           # 本地池打满时「排队中」的最长等待（〔D44〕：只排队，不溢出云端）
EXTRACT_TIMEOUT_S = 180     # 记忆抽取时长上限（一次结构化抽取 + 候选校验；超时即失败，不占隔离队列）


def _make_broker(queue_name: str | None = None) -> ListQueueBroker:
    # socket_timeout=None：redis-py 8 阻塞池默认 5s 读超时，会打断 brpop 长阻塞（worker 崩溃循环根因，
    # 2026-11-22 修复——此前 worker 静默 crash-loop，接 scheduler 调度后才暴露）
    kwargs: dict = {"url": get_settings().valkey_url, "socket_timeout": None}
    if queue_name:
        kwargs["queue_name"] = queue_name
    return ListQueueBroker(**kwargs)


broker = _make_broker()               # 交互队列（默认队列名 taskiq，与存量部署一致）
file_broker = _make_broker(FILE_QUEUE)  # 解析隔离队列（仅 file-worker 容器消费）
# B-W04 三档（〔O10/O31〕）：worker-standard / worker-batch 容器各消费同名队列
standard_broker = _make_broker("standard")
batch_broker = _make_broker("batch")

# 〔D44〕local_only 溢出断言的租户判定：worker 是独立进程，同样要把开关查询注入网关
# （API 进程在 api/router.py 注入；两处组装方一致，否则 worker 侧的抽取/纪要会绕过断言）。
llm_gateway.set_flag_resolver(is_flag_on)


def _ensure_repo_on_path() -> None:
    """把 /app 加回 sys.path（任务执行时调用）。

    原因：taskiq CLI 的 import_object 用 add_cwd_in_path 上下文临时加 cwd，导入 broker 后
    又从 sys.path 移除——fork 子进程继承的 sys.path **不含 /app**，任务体内 `import rules`
    报 ModuleNotFoundError（2026-11-22 修复）。模块顶层自举会在导入期被该上下文清掉，
    必须在任务执行时兜底。
    """
    import sys
    from pathlib import Path

    root = str(Path(__file__).resolve().parent.parent)
    if root not in sys.path:
        sys.path.insert(0, root)


async def _run_isolated(coro, *, tenant_id: int, what: str, on_fail=None) -> dict:
    """解析类任务的公共外壳：会话 + commit + 时长上限。

    worker 任务会话无外层提交方——不 commit 即随 close 回滚（实测发现：抽取结果随 close 丢失）。
    超时/异常不向上抛给 taskiq 了事：on_fail(session, reason) 负责把业务状态落到**终态**。
    此前超时分支只返回 {'ok': False}，任务体被取消后没人写状态，客户端永远轮询到「进行中」
    （I6 全量测试发现）。终态写入用**新会话**：被取消的会话连接状态不可信。
    """
    from infra.db import tenant_session
    from infra.log import get_logger

    log = get_logger("file-worker")
    async with tenant_session(tenant_id) as session:  # I7 RLS：作业按租户拆分（TECH 〔T3〕）
        try:
            async with asyncio.timeout(PARSE_TIMEOUT_S):
                out = await coro(session)
        except TimeoutError:
            reason = f"{what}超时（>{PARSE_TIMEOUT_S}s，已中止）"
        except Exception as exc:  # noqa: BLE001 — 任务体未预期异常：落终态并留日志，不让行卡在「进行中」
            reason = f"{what}异常：{type(exc).__name__}: {exc}"[:300]
            log.error("file task crashed", what=what, tenant_id=tenant_id, error=str(exc), exc_info=True)
        else:
            await session.commit()
            return out
    if on_fail is not None:
        try:
            async with tenant_session(tenant_id) as s2:
                await on_fail(s2, reason)
                await s2.commit()
        except Exception as exc:  # noqa: BLE001
            log.error("file task terminal-state write failed", what=what, error=str(exc))
    return {"ok": False, "reason": reason, "tenant_id": tenant_id}


@broker.task
async def run_rules_for_tenant(tenant_id: int) -> list[dict]:
    """规则作业（按租户入队；PRD 原则 12：AI 全关照常运行，actor_type=rule）。

    P0-04：规则命中 → `rule.*` 触发器事件派发（此前只写 rule_job_log 不派发，
    trigger_rules.yaml 的 4 条 rule.* 监听行静默失效——事件名经 engine.RULE_EVENT 映射，
    「规则 code ≠ 事件名」的实现（qualify_expiry_warn → rule.qualify_expiry）由映射收口；
    机检 check_contracts 断言每个 rule.* 事件有注册规则且有派发点）。
    """
    _ensure_repo_on_path()
    import rules  # noqa: F401  # import 副作用：注册首批规则
    from infra.db import tenant_session
    from rules.engine import run_all_rules

    async with tenant_session(tenant_id) as session:  # I7 RLS：规则作业按租户开事务
        results = await run_all_rules(session, tenant_id)
    # 事件派发在事务提交后（tenant_session 退出即 commit）：refs = 新命中对象，一对象一事件
    from api.trigger_bridge import dispatch_event

    for r in results:
        if r.ok and r.refs:
            for ref in r.refs:
                await dispatch_event(r.event_type, tenant_id, {
                    "obj_type": ref["obj_type"], "obj_id": str(ref["obj_id"]),
                    "rule": r.rule_code, "affected": r.affected,
                })
    return [{"rule": r.rule_code, "affected": r.affected, "ok": r.ok} for r in results]


@standard_broker.task
async def kb_precedent_ingest(tenant_id: int, instance_id: int) -> dict:
    """审批终态 → KB 先例（AI_KB_DESIGN §3.4；确定性模板，非 LLM）。

    在 API 事务提交后入队；worker 独立会话写入，失败不影响审批结果（先例可重跑）。
    """
    _ensure_repo_on_path()
    from infra.db import tenant_session
    from infra.log import get_logger
    from modules.kb.precedent import ingest_approval_precedent

    log = get_logger("kb-precedent-task")
    try:
        async with tenant_session(tenant_id) as session:
            return await ingest_approval_precedent(session, tenant_id, instance_id)
    except Exception as exc:  # noqa: BLE001 — 先例归档失败不回滚审批；记录后人工/重跑补齐
        log.error("kb precedent ingest failed", tenant_id=tenant_id,
                  instance_id=instance_id, error=str(exc), exc_info=True)
        return {"ok": False, "reason": str(exc)[:200]}


@file_broker.task
async def run_bid_pipeline_task(tenant_id: int, request_id: int, run_key: str,
                                materials: dict, skill_body: str | None = None,
                                skill_version: str = "v1", skill_data_class: int | None = None,
                                person: list | tuple | None = None) -> dict:
    """标书起草管道异步执行（P2-08 / §7.12：API 只入队即返，长任务（多轮 LLM）在 file-worker 跑）。

    断点续跑复用既有机制：同 run_key 重入不重跑已完成节点（kb_pipeline_run 产物重建 state）——
    重复入队无重复成本。路由经 GET /bid/requests/{id}/pipeline/status 轮询产物。"""
    _ensure_repo_on_path()
    from infra.db import tenant_session
    from modules.bid.pipeline import Deps, run_bid_pipeline

    async with tenant_session(tenant_id) as session:
        deps = Deps(session=session, tenant_id=tenant_id, run_key=run_key,
                    materials=materials, skill_body=skill_body,
                    skill_version=skill_version, skill_data_class=skill_data_class,
                    person=tuple(person) if person else (0, "pipeline-worker"))
        out = await run_bid_pipeline(deps)
        await session.commit()  # 节点产物落库（草稿区〔R16〕）
    return {"ok": True, "run_key": run_key, "request_id": request_id,
            "sections_count": len(out.get("sections") or {}),
            "latency_ms": out.get("latency_ms")}


@file_broker.task
async def parse_bid_doc(tenant_id: int, tender_doc_id: str) -> dict:
    """招标文件解析（I6；file-worker 职责：解析隔离 + LLM 抽取落 tender_extract）。

    解析面：PDF 文本层（pypdf）/ Word（docx/xlsx 文本抽取）/ 扫描件与照片 OCR（RapidOCR）。
    抽取面：LLM（项目/截止时间/资质/评分点/保证金）+ 逐字段原文回指 citations；
    置信低（字段缺失 ≥2 / OCR 置信低 / LLM 不可用）→ parse_low_confidence=1 + 通知负责人（人工兜底）。
    """
    _ensure_repo_on_path()
    from modules.bid.extract import extract_tender, mark_parse_failed

    async def _do(session):
        from ai.skill_registry import resolve_skill

        resolved = await resolve_skill(session, tenant_id, "bid.extract", agent_id="a5_bid")
        return await extract_tender(session, tenant_id, int(tender_doc_id),
                                    skill_body=resolved.body, skill_version=resolved.version,
                                    skill_data_class=resolved.max_data_class)

    return await _run_isolated(
        _do, tenant_id=tenant_id, what="招标文件解析",
        on_fail=lambda session, reason: mark_parse_failed(session, tenant_id, int(tender_doc_id), reason))


@file_broker.task
async def recheck_quarantined(tenant_id: int, file_id: str) -> dict:
    """隔离文件异步复检（ClamAV 同步闸超时后；AI_SECURITY §5.1 步骤 4）。"""
    _ensure_repo_on_path()
    from modules.kb.file_review import recheck_file

    return await _run_isolated(
        lambda session: recheck_file(session, tenant_id, int(file_id)),
        tenant_id=tenant_id, what="隔离文件复检")


@file_broker.task
async def kb_doc_parse(tenant_id: int, run_key: str, file_id: int, doc_type: str,
                       space_key: str, title: str, data_class: int,
                       actor_id: int = 0, actor_name: str = "kb-pipeline") -> dict:
    """知识文档解析段（AI_KB_DESIGN §4.2 第 2–3 段；file-worker 解析隔离）。

    成功后把嵌入段投递到 standard 队列（解析与 embedding 分离，各自排队互不阻塞）；
    投递失败显式写 failed 节点——否则客户端轮询会永远停在「处理中」。
    """
    _ensure_repo_on_path()
    from modules.kb import ingest_pipeline as pipe

    result = await _run_isolated(
        lambda session: pipe.parse_stage(session, tenant_id, run_key=run_key, file_id=file_id,
                                         doc_type=doc_type, actor=(actor_id, actor_name)),
        tenant_id=tenant_id, what="知识文档解析",
        on_fail=lambda session, reason: pipe.mark_failed(
            session, tenant_id, run_key, pipe.NODE_PARSE, reason))
    if not result.get("ok"):
        return result
    from api.routes.files import _try_enqueue

    enqueued = await _try_enqueue(kb_doc_embed.kiq(
        tenant_id, run_key, file_id, doc_type, space_key, title, data_class, actor_id, actor_name))
    if not enqueued:
        from infra.db import tenant_session

        async with tenant_session(tenant_id) as s2:
            await pipe.mark_failed(s2, tenant_id, run_key, pipe.NODE_EMBED,
                                   "嵌入任务入队失败（队列不可用），请重试")
            await s2.commit()
        return {"ok": False, "reason": "QUEUE.UNAVAILABLE", **result}
    return result


@standard_broker.task
async def kb_doc_embed(tenant_id: int, run_key: str, file_id: int, doc_type: str,
                       space_key: str, title: str, data_class: int,
                       actor_id: int = 0, actor_name: str = "kb-pipeline") -> dict:
    """知识文档嵌入段（切分 + embedding + 入库；standard 队列，不占解析隔离队列）。"""
    _ensure_repo_on_path()
    from modules.kb import ingest_pipeline as pipe

    return await _run_isolated(
        lambda session: pipe.embed_stage(
            session, tenant_id, run_key=run_key, file_id=file_id, space_key=space_key,
            title=title, doc_type=doc_type, data_class=data_class,
            actor=(actor_id, actor_name)),
        tenant_id=tenant_id, what="知识文档嵌入",
        on_fail=lambda session, reason: pipe.mark_failed(
            session, tenant_id, run_key, pipe.NODE_EMBED, reason))


@file_broker.task
async def transcribe_voice(tenant_id: int, file_id: str, ref_type: str | None = None,
                           ref_id: str | None = None) -> dict:
    """语音转写（I6 骨架 + C-R02 扩展；asr 路由档：FunASR/faster-whisper 自托管 → 不可用即挂起不落云）。

    转写 → 说话人分离（FunASR segments）→ 纪要（task.debrief SKILL.md）→ 跟进时间线 +
    行动项 → task.create 的 CW Plan 提案（人确认后建任务；同源同内容去重——设计 v2.2 §5.2）。
    本函数是组装层（modules 禁 import ai 的合法通道）：SKILL.md body 与 Plan 在这里接。"""
    _ensure_repo_on_path()
    from modules.crm.voice_notes import transcribe_and_summarize
    from modules.kb.file_review import mark_stage_failed

    resolved_version = "v1"

    async def _do(session):
        nonlocal resolved_version
        from ai.skill_registry import resolve_skill

        resolved = await resolve_skill(session, tenant_id, "task.debrief", agent_id="a3_project")
        resolved_version = resolved.version
        return await transcribe_and_summarize(session, tenant_id, int(file_id), ref_type, ref_id,
                                              skill_body=resolved.body, skill_version=resolved.version,
                                              skill_data_class=resolved.max_data_class)

    result = await _run_isolated(
        _do, tenant_id=tenant_id, what="语音转写",
        on_fail=lambda session, reason: mark_stage_failed(session, tenant_id, file_id, reason))
    if not result.get("ok") or result.get("replayed"):
        return result
    # 行动项 → task.create 的 CW Plan 提案（组装层；同源去重在 _propose_action_items）
    proposal_error = None
    try:
        proposed = await _run_isolated(
            lambda session: _propose_action_items(session, tenant_id, int(file_id), ref_type, ref_id,
                                                  result.get("action_items") or [],
                                                  skill_version=resolved_version),
            tenant_id=tenant_id, what="行动项提案")
        result["plan_ids"] = proposed
    except Exception as exc:
        proposal_error = str(exc)[:200]
        result["plan_ids"] = []
    if proposal_error:
        result["proposal_error"] = proposal_error  # 纪要已落库，提案失败显式留痕不静默
    return result


async def _propose_action_items(session, tenant_id: int, file_id: int,
                                ref_type: str | None, ref_id: str | None,
                                items: list[dict], *, skill_version: str = "v1") -> list[int]:
    """行动项 → task.create Plan 提案（C-R02；CW——人确认后执行 crm.task.create）。

    去重（两层）：①同源——同 voice_file 已有 task.create 提案（任意态）且内容相同 → 跳过；
    ②registry 执行层幂等（run_id+tool+args_hash 24h）兜底确认后的重复执行。"""

    from ai.plan_service import create_plan
    from modules.identity.models import SysUser
    from sqlalchemy import select as _select
    from sqlalchemy import text as _t

    plan_ids: list[int] = []
    creator = (await session.execute(_select(SysUser).where(SysUser.tenant_id == tenant_id))).scalars().first()
    for it in items:
        content = (it.get("content") or "").strip()
        if not content:
            continue
        dup = (await session.execute(_t(
            "SELECT count(*) FROM ai_plan WHERE tenant_id = :t AND op = 'task.create' "
            "AND deleted_at IS NULL AND diff->'tool_call'->'args'->'related'->>'voice_file' = :f "
            "AND diff->'tool_call'->'args'->>'title' = :c"),
            {"t": tenant_id, "f": str(file_id), "c": content[:255]})).scalar()
        if dup:
            continue  # 同源同内容已提案过（重试/重放）——不重复堆积
        args = {"title": content[:255],
                "description": (it.get("quote") or "")[:2000] or None,
                "related": {"source": "voice_note", "voice_file": str(file_id),
                            "ref_type": ref_type, "ref_id": str(ref_id) if ref_id else None}}
        plan = await create_plan(
            session, tenant_id=tenant_id, agent_id="a3_project", run_id=None, on_behalf=None,
            op="task.create", target_type="voice", target_id=str(file_id),
            diff={"tool_call": {"tool_id": "crm.task.create", "args": args}},
            reason=f"语音纪要行动项（来源逐字：{(it.get('quote') or '')[:60]}）",
            proposed_by=(creator.id if creator else 0), proposed_name="voice_notes",
            current_values=None, skill_version=skill_version)
        plan_ids.append(plan["plan_id"])
    return plan_ids


@file_broker.task
async def memory_extract(tenant_id: int, run_id: str, user_id: int, text: str, anchors: list,
                        source_taint: int = 0) -> dict:
    """记忆抽取（I7；MEMORY §6）：LLM 候选 → 确定性校验 a–g → 只追加合并 → 激活门。

    在隔离队列执行（batch 档）：不占 interactive 并发闸，可被 kill switch 单独暂停而不影响在线问答；
    积压只延迟记忆可见性，不阻塞业务链路。单 run 至多抽取一次（幂等键 run_id）。

    运行记录由本任务落终态（1 成功 / 2 失败）：worker 会话无外层提交方，不回写则调用方永远轮询到「运行中」。"""
    _ensure_repo_on_path()
    import time

    from sqlalchemy import update

    from ai.gateway import KillSwitchActive, check_kill_switch
    from ai.ledger import AgentRun
    from ai.skill_registry import resolve_skill
    from infra.db import tenant_session
    from infra.log import get_logger
    from modules.identity.service import is_flag_on, resolve_membership
    from modules.memory.extract import AUTHOR_AGENT, extract_candidates
    from modules.memory.service import commit_candidates

    log = get_logger("file-worker")
    started = time.monotonic()

    async def _flag_checker(t, key):
        return await is_flag_on(t, key)

    async def _finish(status: int, reason: str | None = None) -> dict:
        """新会话回写终态：业务会话若因异常/超时处于不可信状态，不能复用它。"""
        try:
            async with tenant_session(tenant_id) as s2:
                await s2.execute(update(AgentRun).where(AgentRun.id == int(run_id)).values(
                    status=status, error=(reason or "")[:400] or None,
                    latency_ms=int((time.monotonic() - started) * 1000)))
                await s2.commit()
        except Exception as exc:  # noqa: BLE001 — 终态回写失败只留日志：已提交/已回滚的记忆事实不因此改变
            log.error("memory extract run finalize failed", tenant_id=tenant_id, error=str(exc))
        return {"ok": status == 1, "reason": reason, "tenant_id": tenant_id}

    if not await is_flag_on(tenant_id, "ff_memory"):
        return await _finish(2, "MEMORY.DISABLED")
    try:
        await check_kill_switch(_flag_checker, tenant_id=tenant_id)
    except KillSwitchActive:
        return await _finish(2, "KILL.RUNNING")
    require_serving = "local" if await is_flag_on(tenant_id, "ff_local_only") else None
    try:
        async with asyncio.timeout(EXTRACT_TIMEOUT_S):
            async with tenant_session(tenant_id) as session:
                principal = await resolve_membership(session, user_id, tenant_id)
                if principal is None:
                    return await _finish(2, "MEMBERSHIP.NOT_FOUND")
                resolved = await resolve_skill(session, tenant_id, "memory.extract",
                                               agent_id=AUTHOR_AGENT)
                from modules.memory.policy import (blocked_keys, effective_keys,
                                                   user_memory_enabled)

                tenant_keys = await effective_keys(session, tenant_id)
                exclude = {k for k, v in tenant_keys.items() if v.get("enabled") is False}
                exclude |= await blocked_keys(session, tenant_id)
                if not await user_memory_enabled(session, tenant_id, principal.membership_id):
                    exclude |= {k for k, v in tenant_keys.items() if v.get("scope") == "user"}
                cands = await extract_candidates(tenant_id=tenant_id, run_id=int(run_id), text=text,
                                                 anchors=anchors, require_serving=require_serving,
                                                 skill_body=resolved.body, skill_version=resolved.version,
                                                 skill_data_class=resolved.max_data_class,
                                                 exclude_keys=exclude)
                stats = await commit_candidates(session, p=principal, run_id=int(run_id), author_agent=AUTHOR_AGENT,
                                               sources=[{"kind": "member", "text": text}], source_taint=source_taint,
                                               candidates=cands)
                await session.commit()
    except Exception as exc:  # noqa: BLE001 — 模型不可用/输出不可用/超时：会话随 close 回滚，不落任何记忆
        log.error("memory extract failed", tenant_id=tenant_id, error=str(exc), exc_info=True)
        return await _finish(2, f"EXTRACT.FAILED: {type(exc).__name__}")
    return {**await _finish(1), **stats}


@file_broker.task
async def ocr_file(tenant_id: int, file_id: str) -> dict:
    """图片/扫描件 OCR（I6 APP 拍照建档：名片/招标文件照片 → 文本，落 sys_file.scan_detail.ocr）。"""
    _ensure_repo_on_path()
    from modules.kb.file_review import mark_stage_failed
    from modules.kb.ocr import run_ocr

    return await _run_isolated(
        lambda session: run_ocr(session, tenant_id, int(file_id)),
        tenant_id=tenant_id, what="OCR",
        on_fail=lambda session, reason: mark_stage_failed(session, tenant_id, file_id, reason))


# B-W04 三档 SLA 落码（AI_DESIGN §4.1-5 / 实施路线 A-05；2026-11-28 核查补缺口）：
# interactive 首字 ≤3s 不设整卡超时（在线档语义）；standard/batch 各有整卡上限——
# 超限即取消任务体并如实留痕（排队/执行超时不是静默成功；trigger_tasks 内层已有 run 记账）
STANDARD_SLA_S = 300
BATCH_SLA_S = 600


async def _run_trigger_impl(tenant_id: int, card: dict) -> dict:
    """B-R02 触发任务实现（standard/batch 队列各注册一份同名 task；SLA 按档限时）。"""
    from infra.log import get_logger
    from worker.trigger_tasks import run_trigger_task_safe

    log = get_logger("trigger-sla")
    sla = BATCH_SLA_S if str(card.get("queue_class") or "standard") == "batch" else STANDARD_SLA_S
    try:
        return await asyncio.wait_for(run_trigger_task_safe(tenant_id, card), timeout=sla)
    except asyncio.TimeoutError:
        await log.awarning("trigger task SLA exceeded（任务体已取消）", tenant_id=tenant_id,
                           queue=card.get("queue_class"), sla_s=sla)
        return {"ok": False, "reason": f"QUEUE.SLA_EXCEEDED({sla}s)"}


run_trigger = broker.task(_run_trigger_impl)
run_trigger_std = standard_broker.task(_run_trigger_impl)
run_trigger_batch = batch_broker.task(_run_trigger_impl)
