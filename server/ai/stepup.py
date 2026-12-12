"""EV8 高危操作逐笔授权服务（challenge → confirm → 一次性 consume）。

对标 harness `recovery_cli.py:41-121`：授权码绑定目标（防跨单重放）、短过期（≤10min）、
原子 consume（条件 UPDATE，并发双消费只有一个成功）。与 maker-checker 分层不冲突：
- challenge 与 confirm 必须同人（绑定 plan 的确认人）→ 防凭据转移；
- overlay 的 proposed_by ≠ confirmed_by（skill_registry）→ 防自批——前者防重放，后者防自批。
flag `ff_stepup_grant` off = 现行为（确认通道不加校验）。
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import BigInteger, DateTime, Index, String, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class AiStepupGrant(Base, TenantMixin, AuditMixin):
    """EV8 高危操作逐笔授权（challenge → confirm → 一次性 consume；对标 harness recovery_cli）。

    凭据属性：一次性（条件 UPDATE 原子 consume）、短过期（≤10min）、逐笔绑定
    （target_type+target_id 的 nonce，防跨单重放）——把 step-up 从「会话级」升级为
    「逐笔绑定具体 Plan/动作」。off（flag ff_stepup_grant）= 现行为。
    （模型定义在本模块而非 ledger.py：域实体与服务同处，账本表不再膨胀——W3.4 棘轮口径）
    """

    __tablename__ = "ai_stepup_grant"
    __table_args__ = (
        Index("uq_ai_stepup_grant_challenge", "tenant_id", "challenge", unique=True),
        Index("ix_ai_stepup_grant_target", "tenant_id", "target_type", "target_id", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)  # plan / export / approval_instance
    target_id: Mapped[str] = mapped_column(String(128), nullable=False)
    challenge: Mapped[str] = mapped_column(String(64), nullable=False)   # 绑定目标的 nonce（防跨单重放）
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)   # sha256(code|challenge)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consumed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(128), nullable=True)

CODE_TTL_S = 600  # ≤10min（RFC webhook nonce / PKCE 同量级的短过期实践）

STEPUP_TARGETS = {"plan": "ai_plan", "export": "egress", "approval_instance": "approval"}


class StepupError(Exception):
    """授权失败（fail-closed）；HTTP 侧映射 423 Locked。"""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def _code_hash(code: str, challenge: str) -> str:
    return hashlib.sha256(f"{code}|{challenge}".encode()).hexdigest()


def _normalize_code(code: str | None) -> str:
    return "".join(ch for ch in str(code or "") if ch.isalnum()).upper()


async def issue_challenge(session: AsyncSession, *, tenant_id: int, target_type: str,
                          target_id: str, created_by: str,
                          ttl_s: int = CODE_TTL_S) -> dict:
    """产生绑定目标的一次性授权码：challenge 落库（code_hash），code 仅在响应中出现一次。"""
    if target_type not in STEPUP_TARGETS:
        raise StepupError("STEPUP.TARGET", f"不支持的目标类型 {target_type}")
    if not target_id or not str(target_id).strip():
        raise StepupError("STEPUP.TARGET", "target_id 必填（逐笔绑定）")
    challenge = secrets.token_hex(16)
    code = "".join(secrets.choice("23456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(8))
    from infra.snowflake import new_id

    session.add(AiStepupGrant(
        id=new_id(), tenant_id=tenant_id, target_type=target_type, target_id=str(target_id),
        challenge=challenge, code_hash=_code_hash(code, challenge),
        expires_at=datetime.now(UTC) + timedelta(seconds=ttl_s),
        created_by=created_by, actor_type=1, gmt_create_time=datetime.now(UTC)))
    await session.flush()
    return {"challenge": challenge, "code": code, "expires_in": ttl_s,
            "target": f"{target_type}:{target_id}"}


async def consume_grant(session: AsyncSession, *, tenant_id: int, target_type: str,
                        target_id: str, code: str, consumed_by: str) -> None:
    """原子消费：过期/已消费/绑定不符/码错一律 423（不区分原因，防枚举）。"""
    row = (await session.execute(text(
        "SELECT id, challenge FROM ai_stepup_grant WHERE tenant_id = :t AND target_type = :tt "
        "AND target_id = :ti AND consumed_at IS NULL AND expires_at > now() "
        "ORDER BY gmt_create_time DESC LIMIT 1"),
        {"t": tenant_id, "tt": target_type, "ti": str(target_id)})).mappings().first()
    if row is None:
        raise StepupError("STEPUP.NO_GRANT", "无有效授权（未签发、已过期或已消费）")
    updated = (await session.execute(text(
        "UPDATE ai_stepup_grant SET consumed_at = now(), consumed_by = :by, "
        "gmt_modify_time = now() WHERE id = :id AND consumed_at IS NULL "
        "AND expires_at > now() AND code_hash = :ch"),
        {"by": consumed_by, "id": row["id"], "ch": _code_hash(_normalize_code(code), row["challenge"])})).rowcount
    if int(updated or 0) != 1:
        raise StepupError("STEPUP.CODE_MISMATCH", "授权码无效或已失效")


__all__ = ["CODE_TTL_S", "STEPUP_TARGETS", "StepupError", "consume_grant",
           "issue_challenge", "_normalize_code", "_code_hash"]
