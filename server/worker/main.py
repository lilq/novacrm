"""Taskiq worker 入口（TECH 〔T60〕：Taskiq + taskiq-redis 连 Valkey；OPS §1.2 三档队列）。

启动：`taskiq worker worker.main:broker`（compose 按档注入 TASKIQ_QUEUE，I2 起三档拆分）。
I0 单 worker（interactive 队列）。
"""

from __future__ import annotations

from taskiq_redis import ListQueueBroker

from infra.config import get_settings

# redis:// 协议兼容 Valkey（TECH 〔T61〕）
# socket_timeout=None：redis-py 8 阻塞池默认 5s 读超时，会打断 brpop 长阻塞（worker 崩溃循环根因，
# 2026-11-22 修复——此前 worker 静默 crash-loop，接 scheduler 调度后才暴露）
broker = ListQueueBroker(url=get_settings().valkey_url, socket_timeout=None)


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


@broker.task
async def parse_bid_doc(tenant_id: int, tender_doc_id: str) -> dict:
    """招标文件解析（I6；file-worker 职责：解析隔离 + LLM 抽取落 tender_extract）。

    解析面：PDF 文本层（pypdf）/Word（docx/xlsx 文本抽取）/扫描件检测（平均字符 <20/页
    判 need_ocr → 人工兜底队列，OCR 服务接口留 doc-parse 挂载点）。
    抽取面：LLM（项目/截止时间/资质要求/评分点/保证金）+ 逐字段原文回指 citations；
    置信低（字段缺失 ≥2）→ parse_low_confidence=1 + 通知负责人（人工兜底，验收口径）。
    """
    _ensure_repo_on_path()
    from infra.db import get_session_factory
    from modules.bid.extract import extract_tender

    factory = get_session_factory()
    async with factory() as session:
        result = await extract_tender(session, tenant_id, int(tender_doc_id))
        await session.commit()  # worker 会话无外层提交方——不 commit 即随 close 回滚
    return result


@broker.task
async def recheck_quarantined(tenant_id: int, file_id: str) -> dict:
    """隔离文件异步复检（ClamAV 同步闸超时后；AI_SECURITY §5.1 步骤 4）。"""
    _ensure_repo_on_path()
    from infra.db import get_session_factory
    from modules.kb.file_review import recheck_file

    factory = get_session_factory()
    async with factory() as session:
        out = await recheck_file(session, tenant_id, int(file_id))
        await session.commit()
        return out


@broker.task
async def transcribe_voice(tenant_id: int, file_id: str, ref_type: str | None = None,
                           ref_id: str | None = None) -> dict:
    """语音转写（I6；asr 路由档：FunASR/faster-whisper 自托管 → 不可用即挂起不落云）。

    转写文本 → LLM 结构化纪要（拜访/会议）→ 生成跟进 + 任务（验收：语音 5 分钟 → 纪要+任务）。
    """
    _ensure_repo_on_path()
    from infra.db import get_session_factory
    from modules.crm.voice_notes import transcribe_and_summarize

    factory = get_session_factory()
    async with factory() as session:
        out = await transcribe_and_summarize(session, tenant_id, int(file_id), ref_type, ref_id)
        await session.commit()
        return out
