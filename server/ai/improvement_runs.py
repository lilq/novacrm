"""EV6 改进闭环证据链操作（状态机 + 审计；self-evolving-agent-harness report.json 模式）。

状态机（单向推进，回退只允许到 rejected/rolled_back 终态）：

    proposed → approved → published → adopted
        ↘ rejected          ↘ rolled_back（G4 自动回滚或守卫停投触发）

写入点：
- `ai/evolution/worker.py`（EV7）产候选草案时建行（proposed）；
- `scripts/eval_gate.py paired --improvement-run`（EV1）回写 paired_gate_id；
- `skill_registry.set_skill_status(improvement_run_id=…)`（发布链）回写 published；
- `skill_registry.rollback_on_g4`（G4 自动回滚）回写 rolled_back。

原则 3（不建第二套真相）：本表只存引用与摘要——证据正文全部外链
（`ai_eval_gate.envelope` / `ai_run_events` / `sys_audit_log` 哈希链）。
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, BigInteger, DateTime, Index, String, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin


class AiImprovementRun(Base, TenantMixin, AuditMixin):
    """EV6 改进闭环证据链（self-evolving-agent-harness 对标；report.json 模式的落库形态）。

    一次「失败发现 → 候选修订 → paired 评测 → 灰度发布 → 采用/回退」长过程在本表聚合为
    **一件事**。只做聚合索引：外键/引用指向既有 `ai_eval_gate` / `ai_run_events` /
    `sys_audit_log`，**不复制证据正文、不建第二套哈希链**（与 runlog 分工原则一致）。
    状态机 proposed → approved → published → adopted；任一环节失败 → rejected / rolled_back。
    （模型定义在本模块而非 ledger.py：域实体与状态机同处，账本表不再膨胀——W3.4 棘轮口径）
    """

    __tablename__ = "ai_improvement_run"
    __table_args__ = (
        Index("ix_ai_improvement_run_skill", "tenant_id", "skill_id", "gmt_create_time"),
        Index("ix_ai_improvement_run_status", "status", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # skill_evolution/memory_revision/overlay_rebase
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)  # observe_window/eval_fail/debrief/manual
    skill_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    baseline_skill_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    baseline_body_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    candidate_skill_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    candidate_body_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_refs: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {eval_gate_ids, run_ids, incident_ids, debrief_ids}
    paired_gate_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    publish_gate_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    draft_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # → ai_skill_draft（EV7）
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed")
    proposed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)  # worker/用户标识
    approved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    adopted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rollback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(400), nullable=True)


TRANSITIONS: dict[str, set[str]] = {
    "proposed": {"approved", "rejected"},
    "approved": {"published", "rejected"},
    "published": {"adopted", "rolled_back"},
    "adopted": {"rolled_back"},       # 发布后 G4/守卫仍可回滚（复盘口径：一次采用被撤销）
    "rejected": set(),
    "rolled_back": set(),
}


class ImprovementRunError(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def check_transition(old: str, new: str) -> None:
    if new not in TRANSITIONS:
        raise ImprovementRunError("IMPROVEMENT.STATUS_INVALID", f"非法状态 {new}")
    if old == new:
        return
    if new not in TRANSITIONS.get(old, set()):
        raise ImprovementRunError("IMPROVEMENT.TRANSITION", f"不允许 {old} → {new}")


async def create_run(session: AsyncSession, *, kind: str, trigger: str,
                     tenant_id: int = 0, skill_id: str | None = None,
                     baseline_skill_version: str | None = None,
                     baseline_body_sha: str | None = None,
                     candidate_skill_version: str | None = None,
                     candidate_body_sha: str | None = None,
                     source_refs: dict | None = None,
                     draft_id: int | None = None,
                     proposed_by: str | None = None,
                     notes: str | None = None) -> AiImprovementRun:
    from infra.snowflake import new_id

    run = AiImprovementRun(
        id=new_id(), tenant_id=tenant_id, kind=kind, trigger=trigger,
        skill_id=skill_id, baseline_skill_version=baseline_skill_version,
        baseline_body_sha=baseline_body_sha, candidate_skill_version=candidate_skill_version,
        candidate_body_sha=candidate_body_sha, source_refs=source_refs or {},
        draft_id=draft_id, status="proposed", proposed_by=proposed_by,
        notes=(notes or "")[:400] or None,
        gmt_create_time=datetime.now(UTC))
    session.add(run)
    await session.flush()
    return run


async def transition_run(session: AsyncSession, run_id: int, new_status: str, *,
                         approved_by: str | None = None,
                         paired_gate_id: int | None = None,
                         publish_gate_id: int | None = None,
                         notes: str | None = None,
                         actor_name: str | None = None) -> AiImprovementRun:
    """状态推进（转移表校验 + 时间戳回写 + 审计走 sys_audit_log 哈希链）。"""
    run = (await session.execute(select(AiImprovementRun).where(
        AiImprovementRun.id == run_id))).scalar_one_or_none()
    if run is None:
        raise ImprovementRunError("IMPROVEMENT.NOT_FOUND", f"improvement_run {run_id} 不存在")
    check_transition(run.status, new_status)
    old = run.status
    now = datetime.now(UTC)
    run.status = new_status
    if new_status == "approved":
        run.approved_by = approved_by or run.approved_by
    if paired_gate_id is not None:
        run.paired_gate_id = paired_gate_id
    if publish_gate_id is not None:
        run.publish_gate_id = publish_gate_id
    if new_status == "published":
        run.published_at = run.published_at or now
    elif new_status == "adopted":
        run.adopted_at = run.adopted_at or now
    elif new_status == "rolled_back":
        run.rollback_at = now
    if notes:
        run.notes = ((run.notes or "") + "｜" + notes)[:400]
    from infra.audit_chain import audit_write

    await audit_write(session, run.tenant_id, category="AI", action="improvement.run.status",
                      actor_id=0, actor_name=actor_name or "system",
                      target_type="ai_improvement_run", target_id=str(run.id),
                      before={"status": old}, after={"status": new_status,
                                                     "notes": run.notes})
    await session.flush()
    return run


async def latest_open_for_skill(session: AsyncSession, *, skill_id: str,
                                status: str = "published") -> AiImprovementRun | None:
    """取该 skill 最新指定状态的闭环（rollback_on_g4 回写目标）。"""
    rows = (await session.execute(
        select(AiImprovementRun).where(
            AiImprovementRun.skill_id == skill_id, AiImprovementRun.status == status)
        .order_by(AiImprovementRun.id.desc()).limit(1))).scalars().all()
    return rows[0] if rows else None


async def on_skill_published(session, *, improvement_run_id: int, status: str,
                             skill_ref: str, actor_name: str | None = None) -> None:
    """EV6 skill_registry.set_skill_status 接线：发布回写 published（闭环状态不匹配不阻断发布）。"""
    try:
        await transition_run(session, improvement_run_id, "published",
                             publish_gate_id=None, notes=f"published {status} {skill_ref}",
                             actor_name=actor_name or "skill-registry")
    except ImprovementRunError as exc:  # 闭环状态不匹配不阻断发布（审计已留痕）
        from infra.log import get_logger

        await get_logger("skill-registry").awarning(
            "improvement run publish writeback failed",
            run_id=str(improvement_run_id), code=exc.code)


async def on_skill_rolled_back(session, *, skill_id: str, reason: str,
                               actor_name: str | None = None) -> None:
    """EV6 skill_registry.rollback_on_g4 接线：最新 published 闭环 → rolled_back（证据链终点）。"""
    from infra.log import get_logger

    open_run = await latest_open_for_skill(session, skill_id=skill_id, status="published")
    if open_run is None:
        return
    try:
        await transition_run(session, open_run.id, "rolled_back",
                             notes=f"G4 rollback: {reason}"[:200], actor_name=actor_name)
    except ImprovementRunError as exc:
        await get_logger("skill-registry").awarning(
            "improvement run rollback writeback failed",
            run_id=str(open_run.id), code=exc.code)


__all__ = ["TRANSITIONS", "ImprovementRunError", "AiImprovementRun", "check_transition",
           "create_run", "transition_run", "latest_open_for_skill",
           "on_skill_published", "on_skill_rolled_back"]
