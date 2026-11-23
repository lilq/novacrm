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
from infra.config import get_settings
from modules.identity.service import is_flag_on

FILE_QUEUE = "file-worker"
PARSE_TIMEOUT_S = 600       # 单个解析类任务时长上限（防解析型 DoS）
POOL_WAIT_S = 600           # 本地池打满时「排队中」的最长等待（〔D44〕：只排队，不溢出云端）


def _make_broker(queue_name: str | None = None) -> ListQueueBroker:
    # socket_timeout=None：redis-py 8 阻塞池默认 5s 读超时，会打断 brpop 长阻塞（worker 崩溃循环根因，
    # 2026-11-22 修复——此前 worker 静默 crash-loop，接 scheduler 调度后才暴露）
    kwargs: dict = {"url": get_settings().valkey_url, "socket_timeout": None}
    if queue_name:
        kwargs["queue_name"] = queue_name
    return ListQueueBroker(**kwargs)


broker = _make_broker()               # 交互队列（默认队列名 taskiq，与存量部署一致）
file_broker = _make_broker(FILE_QUEUE)  # 解析隔离队列（仅 file-worker 容器消费）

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


async def _run_isolated(coro, *, tenant_id: int, what: str) -> dict:
    """解析类任务的公共外壳：会话 + commit + 时长上限。

    worker 任务会话无外层提交方——不 commit 即随 close 回滚（实测发现：抽取结果随 close 丢失）。
    超时不吞异常：任务以失败态记录（任务体自行落 failed 状态），不拖垮 worker 事件循环。
    """
    from infra.db import get_session_factory

    factory = get_session_factory()
    async with factory() as session:
        try:
            async with asyncio.timeout(PARSE_TIMEOUT_S):
                out = await coro(session)
        except TimeoutError:
            return {"ok": False, "reason": f"{what}超时（>{PARSE_TIMEOUT_S}s，已中止）", "tenant_id": tenant_id}
        await session.commit()
        return out


@broker.task
async def run_rules_for_tenant(tenant_id: int) -> list[dict]:
    """规则作业（按租户入队；PRD 原则 12：AI 全关照常运行，actor_type=rule）。"""
    _ensure_repo_on_path()
    import rules  # noqa: F401  # import 副作用：注册首批规则
    from infra.db import get_session_factory
    from rules.engine import run_all_rules

    factory = get_session_factory()
    async with factory() as session:
        results = await run_all_rules(session, tenant_id)
    return [{"rule": r.rule_code, "affected": r.affected, "ok": r.ok} for r in results]


@file_broker.task
async def parse_bid_doc(tenant_id: int, tender_doc_id: str) -> dict:
    """招标文件解析（I6；file-worker 职责：解析隔离 + LLM 抽取落 tender_extract）。

    解析面：PDF 文本层（pypdf）/ Word（docx/xlsx 文本抽取）/ 扫描件与照片 OCR（RapidOCR）。
    抽取面：LLM（项目/截止时间/资质/评分点/保证金）+ 逐字段原文回指 citations；
    置信低（字段缺失 ≥2 / OCR 置信低 / LLM 不可用）→ parse_low_confidence=1 + 通知负责人（人工兜底）。
    """
    _ensure_repo_on_path()
    from modules.bid.extract import extract_tender

    return await _run_isolated(
        lambda session: extract_tender(session, tenant_id, int(tender_doc_id)),
        tenant_id=tenant_id, what="招标文件解析")


@file_broker.task
async def recheck_quarantined(tenant_id: int, file_id: str) -> dict:
    """隔离文件异步复检（ClamAV 同步闸超时后；AI_SECURITY §5.1 步骤 4）。"""
    _ensure_repo_on_path()
    from modules.kb.file_review import recheck_file

    return await _run_isolated(
        lambda session: recheck_file(session, tenant_id, int(file_id)),
        tenant_id=tenant_id, what="隔离文件复检")


@file_broker.task
async def transcribe_voice(tenant_id: int, file_id: str, ref_type: str | None = None,
                           ref_id: str | None = None) -> dict:
    """语音转写（I6；asr 路由档：FunASR/faster-whisper 自托管 → 不可用即挂起不落云）。

    转写文本 → LLM 结构化纪要（拜访/会议）→ 生成跟进 + 任务（验收：语音 5 分钟 → 纪要+任务）。
    """
    _ensure_repo_on_path()
    from modules.crm.voice_notes import transcribe_and_summarize

    return await _run_isolated(
        lambda session: transcribe_and_summarize(session, tenant_id, int(file_id), ref_type, ref_id),
        tenant_id=tenant_id, what="语音转写")


@file_broker.task
async def ocr_file(tenant_id: int, file_id: str) -> dict:
    """图片/扫描件 OCR（I6 APP 拍照建档：名片/招标文件照片 → 文本，落 sys_file.scan_detail.ocr）。"""
    _ensure_repo_on_path()
    from modules.kb.ocr import run_ocr

    return await _run_isolated(
        lambda session: run_ocr(session, tenant_id, int(file_id)),
        tenant_id=tenant_id, what="OCR")
