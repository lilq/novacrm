"""报告发布治理（AI_INSIGHT_GOVERNANCE_DESIGN §4.6）。

边界：
- 只允许 approved 报告外发；inbox 是逻辑渠道（报告已在站内可见），外部渠道走 distribution；
- 每个 (report, revision, channel, content_sha) 有稳定 idempotency_key；sent 后不重复发送；
- failed 可重试，attempt_no 递增；dry_run 只返回预览，不写发送台账。
"""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.audit_chain import audit_write
from infra.snowflake import new_id
from modules.distribution.publisher import available_channels, push
from modules.report.models import AiReport, AiReportPublishAttempt, AiReportRevision
from modules.report.renderer import render_channel

MAX_ATTEMPTS = 3
EXTERNAL_CHANNELS = ("feishu", "webhook", "telegram")


def idempotency_key(report_id: int, revision_id: int, channel: str, content_sha: str) -> str:
    raw = f"{report_id}:{revision_id}:{channel}:{content_sha}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


async def _attempt_count(session: AsyncSession, tenant_id: int, key: str) -> int:
    return int((await session.execute(select(func.count()).select_from(AiReportPublishAttempt).where(
        AiReportPublishAttempt.tenant_id == tenant_id,
        AiReportPublishAttempt.idempotency_key == key))).scalar() or 0)


async def _already_sent(session: AsyncSession, tenant_id: int, key: str) -> bool:
    return bool((await session.execute(select(AiReportPublishAttempt.id).where(
        AiReportPublishAttempt.tenant_id == tenant_id,
        AiReportPublishAttempt.idempotency_key == key,
        AiReportPublishAttempt.status == "sent").limit(1))).first())


async def _record(session: AsyncSession, tenant_id: int, report_id: int, revision_id: int,
                  channel: str, key: str, status: str, *, error: str | None = None,
                  external_id: str | None = None) -> AiReportPublishAttempt:
    attempt_no = await _attempt_count(session, tenant_id, key) + 1
    attempt = AiReportPublishAttempt(
        id=new_id(), tenant_id=tenant_id, report_id=report_id, revision_id=revision_id,
        channel=channel[:32], status=status, idempotency_key=key, attempt_no=attempt_no,
        external_id=(external_id or "")[:128] or None, error=(error or "")[:500] or None,
        attempted_at=datetime.now(UTC),
    )
    session.add(attempt)
    await session.flush()
    await audit_write(session, tenant_id, category="REPORT", action="report.publish_attempt",
                      actor_type=4, actor_name="system", target_type="ai_report",
                      target_id=str(report_id),
                      after={"channel": channel, "status": status, "attempt_no": attempt_no,
                             "idempotency_key": key[:16]})
    return attempt


async def publish_report(session: AsyncSession, tenant_id: int, report: AiReport,
                          revision: AiReportRevision, *, channels: list[str],
                          report_url: str = "", dry_run: bool = False,
                          actor: tuple[int, str] = (0, "system")) -> dict:
    if report.status != "approved":
        raise ValueError("REPORT.NOT_APPROVED：报告须先复核通过")
    if not channels:
        raise ValueError("REPORT.NO_CHANNEL：至少选择一个渠道")
    title = report.title
    results: list[dict] = []
    publishers = {p.channel_name: p for p in available_channels()}
    for channel in channels:
        key = idempotency_key(report.id, revision.id, channel, revision.content_sha)
        text = render_channel(revision.content_md, revision.content_json, channel, report_url=report_url)
        if dry_run:
            results.append({"channel": channel, "status": "dry_run", "preview": text})
            continue
        if await _already_sent(session, tenant_id, key):
            results.append({"channel": channel, "status": "skipped", "reason": "already_sent"})
            continue
        if await _attempt_count(session, tenant_id, key) >= MAX_ATTEMPTS:
            results.append({"channel": channel, "status": "exhausted", "reason": "max_attempts"})
            continue
        if channel == "inbox":
            attempt = await _record(session, tenant_id, report.id, revision.id, channel, key,
                                    "sent", external_id=f"report:{report.id}")
            results.append({"channel": channel, "status": "sent", "attempt_no": attempt.attempt_no})
            continue
        publisher = publishers.get(channel)
        if publisher is None:
            attempt = await _record(session, tenant_id, report.id, revision.id, channel, key,
                                    "skipped", error="not_configured")
            results.append({"channel": channel, "status": "skipped", "reason": "not_configured",
                            "attempt_no": attempt.attempt_no})
            continue
        sent = await push(title, text, channels=[publisher])
        result = sent[0] if sent else None
        if result and result.success:
            attempt = await _record(session, tenant_id, report.id, revision.id, channel, key,
                                    "sent", external_id=result.message_id)
            results.append({"channel": channel, "status": "sent", "attempt_no": attempt.attempt_no})
        else:
            error = (result.error if result else "publisher returned no result") or "unknown"
            attempt = await _record(session, tenant_id, report.id, revision.id, channel, key,
                                    "failed", error=error)
            results.append({"channel": channel, "status": "failed", "error": error[:200],
                            "attempt_no": attempt.attempt_no})
    await session.flush()
    return {"report_id": str(report.id), "revision": revision.revision_no,
            "dry_run": dry_run, "attempts": results}


async def list_attempts(session: AsyncSession, tenant_id: int, report_id: int) -> list[dict]:
    rows = (await session.execute(select(AiReportPublishAttempt).where(
        AiReportPublishAttempt.tenant_id == tenant_id,
        AiReportPublishAttempt.report_id == report_id).order_by(
        AiReportPublishAttempt.attempted_at.desc()).limit(100))).scalars().all()
    return [{"channel": r.channel, "status": r.status, "attempt_no": r.attempt_no,
             "external_id": r.external_id, "error": r.error,
             "attempted_at": r.attempted_at.isoformat() if r.attempted_at else None} for r in rows]


__all__ = ["EXTERNAL_CHANNELS", "MAX_ATTEMPTS", "idempotency_key", "list_attempts", "publish_report"]
