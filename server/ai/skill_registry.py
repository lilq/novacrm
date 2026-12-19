"""Skill 生命周期注册表（W3；AI_SKILLS_DESIGN §4/§6/§8）。

Git 仍是技能正文的唯一权威源；本模块只把「平台状态 / 灰度租户 / 租户 overlay」落 DB，
并在运行期给出**唯一**生效版本与约束：

    解析顺序 = overlay（只收窄）→ gray 命中租户 → active → 上一兼容版本（needs_reconfirm）

- `draft/candidate/retired` 不参与新装配；`quarantined` 强制中止；`deprecated` 只允许
  显式版本（在途 run/Plan）或 overlay needs_reconfirm 的 base_version。
- `candidate` ≠ `gray`：前者已过 CI 但未指定租户，不装配；后者必须带非空 `gray_tenants`。
- 新版本发布后，租户 overlay 按 `overlay_schema_version` 重放：兼容 → 自动延续并记
  `rebased_to`；不兼容 → 该租户停留 base_version + `needs_reconfirm`，**不回落平台默认**（S16）。
- 任何解析失败都 fail-closed（抛 `SkillNotAvailable`），不回落到「随便跑一版」。

DB 表不存在时（迁移窗口/离线单测）退回 filesystem 最高版本，并在返回值标 `legacy=True`；
生产启动会先执行 `sync_registry`，迁移完成后不存在该回退路径。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import (ARRAY, BigInteger, DateTime, Index, JSON, String, Text, select,
                        text)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from ai.contracts import EFFECT_ORDER
from ai.ledger import Base
from ai.skill_config import (AUTONOMY_ORDER, COOLING_HOURS, OVERLAY_PATCH_KEYS,
                             OVERLAY_STATES, SKILL_STATUSES, TIGHTEN_KEYS)
from ai.skill_loader import SkillSpec, get_skill, load_skills
from ai.skill_registry_support import (table_exists as _table_exists,
                                        version_num as _version_num)
from ai.skill_hash import (assert_body_consistent as _assert_body_consistent,
                             assert_publishable as _assert_publishable,
                             body_digest as _body_digest)
from infra.db import AuditMixin
from infra.log import get_logger

log = get_logger("skill-registry")

# 常量/白名单移至 ai/skill_config.py（W3.4 拆分）；此处经导入复用。


class SkillNotAvailable(RuntimeError):
    """运行期无法安全装配该技能（未 active / 隔离 / 被租户关闭 / overlay 待重确认）。"""

    def __init__(self, code: str, message: str = "", detail: dict | None = None):
        self.code = code
        self.detail = detail or {}
        super().__init__(message or code)


class SkillRegistryError(RuntimeError):
    """注册表操作非法（状态迁移/overlay 白名单/单调性）。"""

    def __init__(self, code: str, message: str = "", detail: dict | None = None):
        self.code = code
        self.detail = detail or {}
        super().__init__(message or code)


class AiSkill(Base, AuditMixin):
    """平台技能资产（无 tenant_id；正文留在 Git，DB 只存状态与投影）。"""

    __tablename__ = "ai_skill"
    __table_args__ = (
        Index("uq_ai_skill_active", "skill_id", unique=True,
              postgresql_where=text("status = 'active'")),
        Index("uq_ai_skill_gray", "skill_id", unique=True,
              postgresql_where=text("status = 'gray'")),
        Index("ix_ai_skill_domain", "domain", "status"),
    )

    skill_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    version: Mapped[str] = mapped_column(String(32), primary_key=True)
    domain: Mapped[str] = mapped_column(String(64), nullable=False)
    agents: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="candidate")
    frontmatter: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    body_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    body_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    refs: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    constraints: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    acceptance: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    eval_run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    model_binding: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    author_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gray_tenants: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), nullable=False, default=list)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    superseded_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    quarantine_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # EV5 请求级分桶灰度策略：{bps, expand_steps, guards, consecutive_ok_windows}；NULL = 未灰度（行为不变）
    gray_policy: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class AiSkillOverlay(Base, AuditMixin):
    """租户技能 overlay（六键白名单只收窄；maker-checker；同一技能仅一个 effective）。"""

    __tablename__ = "ai_skill_overlay"
    __table_args__ = (
        Index("ix_ai_skill_overlay_tenant_skill", "tenant_id", "skill_id"),
        Index("uq_ai_skill_overlay_effective", "tenant_id", "skill_id", unique=True,
              postgresql_where=text("state = 'effective'")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    skill_id: Mapped[str] = mapped_column(String(128), nullable=False)
    overlay_schema_version: Mapped[int] = mapped_column(nullable=False, default=1)
    base_version: Mapped[str] = mapped_column(String(32), nullable=False)
    patch: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_confirm")
    proposed_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    confirmed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rebased_to: Mapped[str | None] = mapped_column(String(32), nullable=True)
    audit_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cooling_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    eval_run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


@dataclass
class ResolvedSkill:
    """运行期唯一生效技能（调用方只消费这里的版本/正文/约束）。"""

    spec: SkillSpec
    version: str
    body: str
    state: str
    gray: bool
    disabled: bool
    max_effect: str
    autonomy: str
    denied_tools: tuple[str, ...]
    overlay_id: int | None = None
    overlay_state: str | None = None
    rebased_from: str | None = None
    reason: str | None = None
    legacy: bool = False

    @property
    def max_data_class(self) -> int:
        return self.spec.max_data_class

    @property
    def tools_allow(self) -> list[str]:
        denied = set(self.denied_tools)
        return [t for t in self.spec.tools_allow if t not in denied]

    @property
    def execution_mode(self) -> str:
        return self.spec.execution_mode

    @property
    def queue_class(self) -> str:
        return self.spec.queue_class


def _spec_row(spec: SkillSpec, status: str, now: datetime) -> AiSkill:
    frontmatter = {
        "skill_id": spec.skill_id, "version": spec.version, "domain": spec.domain,
        "agents": spec.agents, "tools_allow": spec.tools_allow, "max_effect": spec.max_effect,
        "autonomy_default": spec.autonomy_default, "execution_mode": spec.execution_mode,
        "queue_class": spec.queue_class, "data_classes": spec.data_classes,
        "context_budget_tokens": spec.context_budget_tokens,
        "overlay_schema_version": spec.overlay_schema_version,
        "description": spec.description, "author": spec.author,
        "approved_by": spec.approved_by, "acceptance": spec.acceptance,
    }
    return AiSkill(
        skill_id=spec.skill_id, version=spec.version, domain=spec.domain,
        agents=list(spec.agents), status=status, frontmatter=frontmatter,
        body_hash=_body_digest(spec.body),
        body_ref=None, refs={}, constraints={}, acceptance=dict(spec.acceptance),
        model_binding={}, author_user_id=None, approved_by=spec.approved_by,
        gray_tenants=[], published_at=now if status in ("active", "gray", "deprecated") else None,
        retired_at=now if status == "retired" else None,
        superseded_by=None, quarantine_reason=None,
    )


async def sync_registry(session: AsyncSession, *, commit: bool = True) -> dict:
    """把 Git 技能同步进 DB 状态表（幂等）。

    - 某技能首次入库：最高版本 active，其余 deprecated（保持现有运行行为）；
    - 后续新增版本：一律 candidate（不自动上线，必须经状态迁移审批）。
    """
    specs = load_skills()
    existing = {
        (r.skill_id, r.version): r
        for r in (await session.execute(select(AiSkill))).scalars().all()
    }
    by_skill: dict[str, list[SkillSpec]] = {}
    for spec in specs.values():
        by_skill.setdefault(spec.skill_id, []).append(spec)

    now = datetime.now(UTC)
    inserted = 0
    for skill_id, versions in by_skill.items():
        known = [v for v in versions if (skill_id, v.version) in existing]
        if not known:
            # Git 升版本后旧版本文件被替换（如 v1→v2 只留 v2 文件）：DB 已有该 skill 的行 →
            # 新版本一律 candidate（不自动上线，唯一 active 由状态机迁移产生——实测修复：
            # 此前该场景误走「首次入库」分支把新版本设 active，撞 uq_ai_skill_active 唯一索引，
            # 且绕过了 candidate→gray→active 发布链与 EV1/EV2 门禁）；
            # 真正的首次入库（DB 无该 skill 任何行）才 active，保持现有运行行为。
            has_db_rows = any(k[0] == skill_id for k in existing)
            if not has_db_rows:
                versions_sorted = sorted(versions, key=lambda s: _version_num(s.version))
                highest = versions_sorted[-1].version
                for spec in versions_sorted:
                    status = "active" if spec.version == highest else "deprecated"
                    session.add(_spec_row(spec, status, now))
                    inserted += 1
                continue
        for spec in versions:
            if (skill_id, spec.version) not in existing:
                session.add(_spec_row(spec, "candidate", now))
                inserted += 1
    if commit:
        await session.commit()
    else:
        await session.flush()
    return {"skills": len(by_skill), "inserted": inserted}


async def _load_rows(session: AsyncSession, skill_id: str) -> list[AiSkill] | None:
    if not await _table_exists(session, "ai_skill"):
        return None
    try:
        return list((await session.execute(
            select(AiSkill).where(AiSkill.skill_id == skill_id))).scalars().all())
    except SQLAlchemyError as exc:
        await log.awarning("skill registry read failed", skill_id=skill_id, error=str(exc))
        return None


def _choose_version(rows: list[AiSkill], specs: dict[str, SkillSpec], tenant_id: int,
                    requested_version: str | None) -> tuple[SkillSpec, str, bool]:
    """从 DB 行选择生效版本 → (spec, state, gray)。失败抛 SkillNotAvailable。"""
    if requested_version:
        key = f"{rows[0].skill_id if rows else ''}@{requested_version}"
        spec = specs.get(key)
        if spec is None:
            raise SkillNotAvailable("SKILL.NOT_FOUND", f"未注册版本 {key}")
        row = next((r for r in rows if r.version == requested_version), None)
        if row is None:
            raise SkillNotAvailable("SKILL.NOT_FOUND", f"{key} 未入库")
        if row.status in ("quarantined", "retired"):
            raise SkillNotAvailable(f"SKILL.{row.status.upper()}",
                                    f"{key} 状态 {row.status}，禁止装配")
        if row.status in ("draft", "candidate"):
            raise SkillNotAvailable("SKILL.NOT_ACTIVE", f"{key} 尚未发布（{row.status}）")
        # active/gray/deprecated：显式版本用于在途 run/Plan，允许 deprecated
        _assert_body_consistent(row, spec)  # EV2：装配前哈希强校验（fail-closed）
        return spec, row.status, row.status == "gray"

    gray = [r for r in rows if r.status == "gray" and tenant_id in (r.gray_tenants or [])]
    if gray:
        row = max(gray, key=lambda r: _version_num(r.version))
        spec = specs.get(f"{row.skill_id}@{row.version}")
        if spec is None:
            raise SkillNotAvailable("SKILL.VERSION_MISSING",
                                    f"{row.skill_id}@{row.version} 的正文不在镜像内")
        _assert_body_consistent(row, spec)  # EV2
        return spec, "gray", True

    active = [r for r in rows if r.status == "active"]
    if active:
        row = max(active, key=lambda r: _version_num(r.version))
        spec = specs.get(f"{row.skill_id}@{row.version}")
        if spec is None:
            raise SkillNotAvailable("SKILL.VERSION_MISSING",
                                    f"{row.skill_id}@{row.version} 的正文不在镜像内")
        _assert_body_consistent(row, spec)  # EV2
        return spec, "active", False

    quarantined = [r for r in rows if r.status == "quarantined"]
    if quarantined:
        raise SkillNotAvailable("SKILL.QUARANTINED",
                                f"{rows[0].skill_id} 处于隔离态：{quarantined[0].quarantine_reason or '无原因记录'}")
    raise SkillNotAvailable("SKILL.NOT_ACTIVE",
                            f"{rows[0].skill_id if rows else 'skill'} 没有 active/gray 版本（candidate 不参与运行）")


def _overlay_compatible(spec: SkillSpec, overlay: AiSkillOverlay) -> bool:
    return int(spec.overlay_schema_version) == int(overlay.overlay_schema_version or 1)


def _validate_patch(spec: SkillSpec, patch: dict) -> dict:
    if not isinstance(patch, dict):
        raise SkillRegistryError("SKILL.OVERLAY_INVALID", "overlay.patch 必须是对象")
    unknown = set(patch) - OVERLAY_PATCH_KEYS
    if unknown:
        raise SkillRegistryError("SKILL.OVERLAY_KEY", f"overlay 不允许键 {sorted(unknown)}（白名单六键）")
    out: dict = {}
    if "disable" in patch:
        if not isinstance(patch["disable"], bool):
            raise SkillRegistryError("SKILL.OVERLAY_INVALID", "disable 必须是布尔值")
        if patch["disable"]:
            out["disable"] = True
    if "max_effect" in patch:
        value = str(patch["max_effect"]).upper()
        if value not in EFFECT_ORDER:
            raise SkillRegistryError("SKILL.OVERLAY_INVALID", f"max_effect 非法：{value}")
        # FORBIDDEN 是「完全禁止」档（EFFECT_ORDER 里 rank 最小 = 最严），永远可加严；
        # 其余档只允许 ≤ 平台声明（CONFIRM_WRITE→READ 可，READ→CONFIRM_WRITE 不可）。
        if value != "FORBIDDEN" and (
                spec.max_effect == "FORBIDDEN"
                or EFFECT_ORDER[value] > EFFECT_ORDER[spec.max_effect]):
            raise SkillRegistryError("SKILL.OVERLAY_WIDEN",
                                     f"max_effect 只能降：{value} > 平台 {spec.max_effect}")
        out["max_effect"] = value
    if "autonomy" in patch:
        value = str(patch["autonomy"]).upper()
        if value not in AUTONOMY_ORDER:
            raise SkillRegistryError("SKILL.OVERLAY_INVALID", f"autonomy 非法：{value}")
        if AUTONOMY_ORDER[value] > AUTONOMY_ORDER[spec.autonomy_default]:
            raise SkillRegistryError("SKILL.OVERLAY_WIDEN",
                                     f"autonomy 只能降：{value} > 平台 {spec.autonomy_default}")
        out["autonomy"] = value
    if "tighten" in patch:
        tighten = patch["tighten"]
        if not isinstance(tighten, dict):
            raise SkillRegistryError("SKILL.OVERLAY_INVALID", "tighten 必须是对象")
        unknown_t = set(tighten) - TIGHTEN_KEYS
        if unknown_t:
            raise SkillRegistryError("SKILL.OVERLAY_KEY", f"tighten 不允许键 {sorted(unknown_t)}")
        cleaned: dict = {}
        deny = tighten.get("tools.deny")
        if deny is not None:
            if not isinstance(deny, list) or not all(isinstance(x, str) and x for x in deny):
                raise SkillRegistryError("SKILL.OVERLAY_INVALID", "tighten.tools.deny 必须是字符串列表")
            cleaned["tools.deny"] = sorted(set(deny))
        max_items = tighten.get("max_output_items")
        if max_items is not None:
            if not isinstance(max_items, int) or max_items <= 0:
                raise SkillRegistryError("SKILL.OVERLAY_INVALID", "tighten.max_output_items 必须是正整数")
            cleaned["max_output_items"] = max_items
        words = tighten.get("forbid_words")
        if words is not None:
            if not isinstance(words, list) or not all(isinstance(x, str) and x for x in words):
                raise SkillRegistryError("SKILL.OVERLAY_INVALID", "tighten.forbid_words 必须是字符串列表")
            cleaned["forbid_words"] = words
        ops = tighten.get("require_human_confirm_on")
        if ops is not None:
            if not isinstance(ops, list) or not all(isinstance(x, str) and x for x in ops):
                raise SkillRegistryError("SKILL.OVERLAY_INVALID",
                                         "tighten.require_human_confirm_on 必须是字符串列表")
            cleaned["require_human_confirm_on"] = ops
        out["tighten"] = cleaned
    if "context_vars" in patch:
        cv = patch["context_vars"]
        if not isinstance(cv, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in cv.items()):
            raise SkillRegistryError("SKILL.OVERLAY_INVALID", "context_vars 必须是 {字符串: 字符串}")
        for k, v in cv.items():
            if "\n" in v or "\r" in v or len(v) > 400:
                raise SkillRegistryError("SKILL.OVERLAY_INVALID",
                                         f"context_vars.{k} 含换行或超过 400 字（S20）")
        out["context_vars"] = cv
    if "locale" in patch:
        loc = patch["locale"]
        if not isinstance(loc, list) or not all(isinstance(x, str) and x for x in loc):
            raise SkillRegistryError("SKILL.OVERLAY_INVALID", "locale 必须是字符串列表")
        out["locale"] = loc
    return out


async def effective_skill_overlay(session: AsyncSession, tenant_id: int,
                                  skill_id: str) -> AiSkillOverlay | None:
    if not await _table_exists(session, "ai_skill_overlay"):
        return None
    rows = (await session.execute(
        select(AiSkillOverlay).where(
            AiSkillOverlay.tenant_id == tenant_id, AiSkillOverlay.skill_id == skill_id,
            AiSkillOverlay.state.in_(("effective", "needs_reconfirm"))))).scalars().all()
    if not rows:
        return None
    # 唯一索引保证最多一个 effective；needs_reconfirm 优先（说明新版本不兼容）
    return sorted(rows, key=lambda r: (r.state == "needs_reconfirm", r.id))[0]


async def resolve_skill(session: AsyncSession, tenant_id: int, skill_id: str, *,
                        version: str | None = None,
                        agent_id: str | None = None,
                        run_id: int | str | None = None,
                        rollout_bps_enabled: bool = False) -> ResolvedSkill:
    """运行期唯一入口：状态机 + 租户 overlay → 生效版本/正文/约束。

    EV5：`rollout_bps_enabled`（调用方按 flag `ff_skill_rollout_bps` 注入）且 `run_id` 非空时，
    gray 命中租户还要过请求级 bps 分桶（`gray_tenants ∩ bps` 双闸）；不命中 → 该请求回落
    active 版本（同 run 内不混版本）。flag off / run_id 缺省 = 纯 gray_tenants 现行为。
    """
    specs = load_skills()
    if f"{skill_id}@{version}" not in specs and version is None:
        # 未注册技能：与 loader 同口径 fail-closed（不再隐式回落）
        if not any(k.startswith(f"{skill_id}@") for k in specs):
            raise SkillNotAvailable("SKILL.NOT_FOUND", f"未注册 Skill: {skill_id}")

    rows = await _load_rows(session, skill_id)
    if rows is None:
        spec = get_skill(skill_id, version)
        return ResolvedSkill(
            spec=spec, version=spec.version, body=spec.body, state="legacy", gray=False,
            disabled=False, max_effect=spec.max_effect, autonomy=spec.autonomy_default,
            denied_tools=(), legacy=True,
            reason="注册表未建表（迁移窗口/离线）——按 filesystem 最高版本运行（legacy 路径未做 EV2 哈希校验）",
        )
    if not rows:
        # 表已建但该技能尚未 sync：按 filesystem 最高版本补齐（生产启动 sync 会覆盖）
        spec = get_skill(skill_id, version)
        return ResolvedSkill(
            spec=spec, version=spec.version, body=spec.body, state="unsynced", gray=False,
            disabled=False, max_effect=spec.max_effect, autonomy=spec.autonomy_default,
            denied_tools=(), legacy=True,
            reason="技能尚未写入 ai_skill（请执行 sync_registry；legacy 路径未做 EV2 哈希校验）",
        )

    # EV5 请求级分桶：gray 命中租户但 bps 未命中 → 本请求移除 gray 候选，自然回落 active
    if rollout_bps_enabled and run_id is not None and version is None:
        from .skill_rollout import filter_gray_by_bps

        rows = filter_gray_by_bps(rows, tenant_id=tenant_id, skill_id=skill_id, run_id=run_id)

    spec, state, gray = _choose_version(rows, specs, tenant_id, version)
    if agent_id and spec.agents and agent_id not in spec.agents:
        raise SkillNotAvailable("SKILL.AGENT_MISMATCH",
                                f"{spec.skill_id}@{spec.version} 未授权 agent {agent_id}（声明 {spec.agents}）")

    overlay = await effective_skill_overlay(session, tenant_id, skill_id)
    max_effect, autonomy = spec.max_effect, spec.autonomy_default
    denied: tuple[str, ...] = ()
    overlay_id, overlay_state, rebased_from, reason = None, None, None, None
    if overlay is not None:
        overlay_id, overlay_state = overlay.id, overlay.state
        base_spec = specs.get(f"{skill_id}@{overlay.base_version}")
        compatible = base_spec is not None and _overlay_compatible(spec, overlay)
        if overlay.state == "needs_reconfirm" or not compatible:
            if base_spec is None:
                raise SkillNotAvailable("SKILL.OVERLAY_BASE_MISSING",
                                        f"overlay#{overlay.id} base_version={overlay.base_version} 的正文不在镜像内")
            if overlay.state == "needs_reconfirm" or not _overlay_compatible(base_spec, overlay):
                spec, state = base_spec, "needs_reconfirm"
                reason = ("overlay 与平台新版本不兼容，继续使用上一兼容版本（不回落默认，S16）")
        else:
            rebased_from = overlay.base_version if overlay.base_version != spec.version else None
        try:
            patch = _validate_patch(spec, overlay.patch or {})
        except SkillRegistryError as exc:  # 存量坏 overlay：fail-closed（不允许带病放宽）
            raise SkillNotAvailable("SKILL.OVERLAY_INVALID", str(exc)) from exc
        if patch.get("disable"):
            raise SkillNotAvailable("SKILL.DISABLED",
                                    f"{skill_id} 已被租户 overlay#{overlay.id} 关闭")
        max_effect = patch.get("max_effect", max_effect)
        autonomy = patch.get("autonomy", autonomy)
        denied = tuple((patch.get("tighten") or {}).get("tools.deny") or ())

    # CC12：package-only 租户的技能必须命中已安装包的准入模式（无包 = 全拒）
    from ai.packages.loader import enforce_package_only

    await enforce_package_only(session, tenant_id, skill_id)
    return ResolvedSkill(
        spec=spec, version=spec.version, body=spec.body, state=state, gray=gray,
        disabled=False, max_effect=max_effect, autonomy=autonomy, denied_tools=denied,
        overlay_id=overlay_id, overlay_state=overlay_state, rebased_from=rebased_from,
        reason=reason,
    )


async def try_resolve_skill(session: AsyncSession, tenant_id: int, skill_id: str, *,
                            version: str | None = None,
                            agent_id: str | None = None) -> ResolvedSkill | None:
    """未注册 → None（供保留内联兜底 prompt 的入口）；其余治理拒绝照常抛出。"""
    try:
        return await resolve_skill(session, tenant_id, skill_id, version=version, agent_id=agent_id)
    except SkillNotAvailable as exc:
        if exc.code == "SKILL.NOT_FOUND":
            return None
        raise


def _check_transition(old: str, new: str) -> None:
    if new not in SKILL_STATUSES:
        raise SkillRegistryError("SKILL.STATUS_INVALID", f"非法状态 {new}（{SKILL_STATUSES}）")
    if old == new:
        return
    allowed = {
        "draft": {"candidate", "retired"},
        "candidate": {"gray", "retired"},
        "gray": {"active", "candidate", "quarantined", "retired"},
        "active": {"deprecated", "quarantined", "retired"},
        "deprecated": {"active", "retired"},
        "quarantined": {"active", "deprecated", "retired"},
        "retired": set(),
    }
    if new not in allowed.get(old, set()):
        raise SkillRegistryError("SKILL.TRANSITION", f"不允许状态迁移 {old} → {new}")


async def set_skill_status(session: AsyncSession, skill_id: str, version: str, status: str, *,
                           gray_tenants: list[int] | None = None,
                           reason: str | None = None,
                           actor_id: int | None = None,
                           actor_name: str | None = None,
                           require_paired_gate: bool = False,
                           improvement_run_id: int | None = None) -> dict:
    """平台状态迁移（唯一 active / 唯一 gray 由 DB 部分索引兜底）。

    `require_paired_gate`（EV1）：candidate → gray 迁移前要求存在覆盖候选 body_hash 的
    paired replay pass 结论（`ai_eval_gate`，envelope.subject.paired=true）；调用方按
    flag `ff_eval_paired_replay` 决定传 True。default False = 现行为（flag off 语义）。
    """
    row = (await session.execute(select(AiSkill).where(
        AiSkill.skill_id == skill_id, AiSkill.version == version))).scalar_one_or_none()
    if row is None:
        raise SkillRegistryError("SKILL.NOT_FOUND", f"{skill_id}@{version} 未入库")
    _check_transition(row.status, status)
    now = datetime.now(UTC)
    old = row.status
    approved_body_hash: str | None = None
    if status in ("gray", "active"):
        # EV2 发布校验：发布前必须证明 DB 行登记哈希 == 镜像正文哈希（批准的即所发布的），
        # 产物哈希随审计留痕，供事后验证「评测对象 = 运行对象」。
        approved_body_hash = _assert_publishable(row, get_skill(skill_id, version))
        if status == "gray" and require_paired_gate:
            # EV1 前置门：paired replay pass 且哈希钉扎命中该候选，才允许进入灰度
            from .evals.paired_replay import assert_paired_gate_or_raise

            await assert_paired_gate_or_raise(session, skill_id=skill_id, version=version,
                                              body_sha=approved_body_hash)

    if status == "gray":
        tenants = [int(t) for t in (gray_tenants or row.gray_tenants or [])]
        if not tenants:
            raise SkillRegistryError("SKILL.GRAY_EMPTY", "gray 必须指定非空 gray_tenants")
        for other in (await session.execute(select(AiSkill).where(
                AiSkill.skill_id == skill_id, AiSkill.status == "gray",
                AiSkill.version != version))).scalars().all():
            other.status = "candidate"
            other.gray_tenants = []
        row.gray_tenants = tenants
    elif status == "active":
        for other in (await session.execute(select(AiSkill).where(
                AiSkill.skill_id == skill_id, AiSkill.status == "active",
                AiSkill.version != version))).scalars().all():
            other.status = "deprecated"
            other.superseded_by = version
        row.published_at = row.published_at or now
        row.gray_tenants = []
    elif status == "quarantined":
        row.quarantine_reason = (reason or "")[:255] or "人工隔离"
    elif status == "deprecated":
        row.superseded_by = row.superseded_by or None
    elif status == "retired":
        row.retired_at = now
    row.status = status
    row.modifier_id, row.modifier_name = actor_id, actor_name
    row.gmt_modify_time = now
    await session.flush()
    from infra.audit_chain import audit_write

    await audit_write(session, 0, category="AI", action="skill.status",
                      actor_id=actor_id, actor_name=actor_name,
                      target_type="ai_skill", target_id=f"{skill_id}@{version}",
                      before={"status": old}, after={"status": status,
                                                     "gray_tenants": row.gray_tenants,
                                                     "body_hash": approved_body_hash,
                                                     "reason": reason})
    if improvement_run_id is not None and status in ("gray", "active"):
        # EV6：携带闭环 id 的发布回写 improvement_run=published（证据链聚合点之一）
        from .improvement_runs import on_skill_published

        await on_skill_published(session, improvement_run_id=improvement_run_id,
                                 status=status, skill_ref=f"{skill_id}@{version}",
                                 actor_name=actor_name)
    return {"skill_id": skill_id, "version": version, "status": status,
            "gray_tenants": list(row.gray_tenants or []), "reason": row.quarantine_reason}


async def rollback_on_g4(session: AsyncSession, skill_id: str, *, reason: str,
                         actor_name: str = "eval-g4") -> dict:
    """G4 超阈值自动回滚（AI_EVAL §5.2）：当前 active → quarantined，回退上一 deprecated → active。

    只改状态机，不删版本；审计走 `set_skill_status` 的 AI 类别（另补一条 AI_EVAL_CONFIG）。
    """
    rows = await _load_rows(session, skill_id)
    if not rows:
        raise SkillRegistryError("SKILL.NOT_FOUND", f"未注册 Skill: {skill_id}")
    active = [r for r in rows if r.status == "active"]
    if not active:
        raise SkillRegistryError("SKILL.NOT_ACTIVE", f"{skill_id} 没有 active 版本可回滚")
    current = max(active, key=lambda r: _version_num(r.version))
    quarantined = await set_skill_status(
        session, skill_id, current.version, "quarantined",
        reason=f"G4 auto-rollback: {reason}"[:255], actor_name=actor_name)
    previous = [r for r in rows
                if r.status == "deprecated" and _version_num(r.version) < _version_num(current.version)]
    restored = None
    restore_skip: str | None = None
    if previous:
        from .skill_loader import SkillLintError

        prev = max(previous, key=lambda r: _version_num(r.version))
        try:
            restored = await set_skill_status(
                session, skill_id, prev.version, "active",
                reason=f"G4 auto-rollback restore: {reason}"[:255], actor_name=actor_name)
        except (SkillNotAvailable, SkillLintError) as exc:
            # EV2 fail-closed 的回滚边界：恢复目标正文不在镜像（如升版后旧文件已删，
            # get_skill 抛 SkillLintError）——「不确定恢复绝不恢复」，保持 quarantine
            # 由人工处置，证据链照常终结
            restore_skip = f"{getattr(exc, 'code', type(exc).__name__)}: {exc}"
            await log.awarning("rollback restore skipped", skill_id=skill_id,
                               version=prev.version, error=str(exc))
    from infra.audit_chain import audit_write

    await audit_write(session, 0, category="AI_EVAL_CONFIG", action="eval.g4.rollback",
                      actor_id=0, actor_name=actor_name, target_type="ai_skill",
                      target_id=f"{skill_id}@{current.version}",
                      after={"reason": reason, "quarantined": quarantined,
                             "restored": restored, "restore_skip": restore_skip})
    # EV6：G4 自动回滚回写该 skill 最新 published 闭环 → rolled_back（证据链终点）
    from .improvement_runs import on_skill_rolled_back

    await on_skill_rolled_back(session, skill_id=skill_id, reason=reason, actor_name=actor_name)
    return {"skill_id": skill_id, "quarantined": quarantined, "restored": restored}


async def propose_skill_overlay(session: AsyncSession, tenant_id: int, skill_id: str, *,
                                patch: dict, proposed_by: int, note: str | None = None,
                                base_version: str | None = None,
                                single_admin: bool = False) -> dict:
    """租户提交 overlay（结构/单调性机器校验；生效需另一管理员确认）。"""
    from ai.packages.loader import enforce_overlay_policy

    await enforce_overlay_policy(tenant_id)
    rows = await _load_rows(session, skill_id)
    if not rows:
        raise SkillRegistryError("SKILL.NOT_FOUND", f"未注册 Skill: {skill_id}")
    active = [r for r in rows if r.status == "active"]
    base = base_version or (max(active, key=lambda r: _version_num(r.version)).version if active else None)
    if not base:
        raise SkillRegistryError("SKILL.NOT_ACTIVE", f"{skill_id} 没有 active 版本可绑定")
    spec = get_skill(skill_id, base)
    cleaned = _validate_patch(spec, patch)
    if not cleaned:
        raise SkillRegistryError("SKILL.OVERLAY_EMPTY", "overlay.patch 不能为空（至少 disable/max_effect 等一项）")
    now = datetime.now(UTC)
    from infra.snowflake import new_id

    row = AiSkillOverlay(
        id=new_id(), tenant_id=tenant_id, skill_id=skill_id,
        overlay_schema_version=int(spec.overlay_schema_version), base_version=base,
        patch=cleaned, state="pending_confirm", proposed_by=proposed_by, confirmed_by=None,
        effective_from=None, rebased_to=None, audit_note=(note or "")[:255] or None,
        cooling_until=(now + timedelta(hours=COOLING_HOURS)) if single_admin else None,
        eval_run_id=None, creator_id=proposed_by, creator_name=None, gmt_create_time=now,
    )
    session.add(row)
    await session.flush()
    return {"id": str(row.id), "skill_id": skill_id, "base_version": base,
            "patch": cleaned, "state": row.state,
            "cooling_until": row.cooling_until, "proposed_by": str(proposed_by)}


async def confirm_skill_overlay(session: AsyncSession, tenant_id: int, overlay_id: int,
                                confirmed_by: int, *, actor_name: str | None = None) -> dict:
    row = (await session.execute(select(AiSkillOverlay).where(
        AiSkillOverlay.id == overlay_id,
        AiSkillOverlay.tenant_id == tenant_id))).scalar_one_or_none()
    if row is None:
        raise SkillRegistryError("SKILL.OVERLAY_NOT_FOUND", f"overlay#{overlay_id} 不存在")
    if row.state not in ("pending_confirm", "needs_reconfirm", "effective"):
        raise SkillRegistryError("SKILL.OVERLAY_STATE", f"overlay#{overlay_id} 状态 {row.state} 不可确认")
    if row.proposed_by == confirmed_by:
        raise SkillRegistryError("SKILL.OVERLAY_SOD", "确认人不得与提交人相同（maker-checker）")
    now = datetime.now(UTC)
    if row.state == "pending_confirm" and row.cooling_until and now < row.cooling_until:
        raise SkillRegistryError("SKILL.OVERLAY_COOLING",
                                 f"单管理员冷静期至 {row.cooling_until.isoformat()}，期间不可生效")
    rows = await _load_rows(session, row.skill_id)
    active = [r for r in rows or [] if r.status == "active"]
    if not active:
        raise SkillRegistryError("SKILL.NOT_ACTIVE", f"{row.skill_id} 当前无 active 版本")
    active_row = max(active, key=lambda r: _version_num(r.version))
    spec = get_skill(row.skill_id, active_row.version)
    if not _overlay_compatible(spec, row):
        raise SkillRegistryError(
            "SKILL.OVERLAY_INCOMPATIBLE",
            f"overlay schema v{row.overlay_schema_version} 与当前 active 版本不兼容，需先 rebase")
    cleaned = _validate_patch(spec, row.patch or {})
    # 同一 (tenant, skill) 只能有一个 effective：旧 overlay 置 withdrawn（不改写历史行）
    for other in (await session.execute(select(AiSkillOverlay).where(
            AiSkillOverlay.tenant_id == tenant_id, AiSkillOverlay.skill_id == row.skill_id,
            AiSkillOverlay.state == "effective", AiSkillOverlay.id != row.id))).scalars().all():
        other.state = "withdrawn"
        other.audit_note = ((other.audit_note or "") + "｜被新 overlay 替代")[:255]
    row.patch = cleaned
    row.base_version = active_row.version
    row.rebased_to = active_row.version
    row.state = "effective"
    row.confirmed_by = confirmed_by
    row.effective_from = now
    row.cooling_until = None
    row.modifier_id = confirmed_by
    row.modifier_name = actor_name
    row.gmt_modify_time = now
    await session.flush()
    from infra.audit_chain import audit_write

    await audit_write(session, tenant_id, category="AI", action="skill.overlay.effective",
                      actor_id=confirmed_by, actor_name=actor_name,
                      target_type="ai_skill_overlay", target_id=str(row.id),
                      before={"state": "pending_confirm"}, after={"state": "effective",
                                                                  "patch": cleaned,
                                                                  "base_version": row.base_version})
    return {"id": str(row.id), "state": row.state, "base_version": row.base_version,
            "rebased_to": row.rebased_to, "patch": cleaned}


async def set_overlay_state(session: AsyncSession, tenant_id: int, overlay_id: int, state: str,
                            actor_id: int, *, actor_name: str | None = None,
                            note: str | None = None) -> dict:
    """withdraw（提交人撤回）/ suspend（租户临时停止）/ reactivate（重新确认）。"""
    if state not in ("withdrawn", "suspended", "effective"):
        raise SkillRegistryError("SKILL.OVERLAY_STATE", f"非法 overlay 状态 {state}")
    row = (await session.execute(select(AiSkillOverlay).where(
        AiSkillOverlay.id == overlay_id,
        AiSkillOverlay.tenant_id == tenant_id))).scalar_one_or_none()
    if row is None:
        raise SkillRegistryError("SKILL.OVERLAY_NOT_FOUND", f"overlay#{overlay_id} 不存在")
    before = row.state
    if state == "effective":
        return await confirm_skill_overlay(session, tenant_id, overlay_id, actor_id, actor_name=actor_name)
    row.state = state
    row.audit_note = ((row.audit_note or "") + f"｜{note or state}")[:255]
    row.modifier_id, row.modifier_name = actor_id, actor_name
    row.gmt_modify_time = datetime.now(UTC)
    await session.flush()
    from infra.audit_chain import audit_write

    await audit_write(session, tenant_id, category="AI", action=f"skill.overlay.{state}",
                      actor_id=actor_id, actor_name=actor_name,
                      target_type="ai_skill_overlay", target_id=str(row.id),
                      before={"state": before}, after={"state": state, "note": note})
    return {"id": str(row.id), "state": state}


__all__ = [
    "AiSkill", "AiSkillOverlay", "ResolvedSkill", "SkillNotAvailable", "SkillRegistryError",
    "SKILL_STATUSES", "OVERLAY_STATES", "sync_registry", "resolve_skill", "try_resolve_skill",
    "effective_skill_overlay", "propose_skill_overlay", "confirm_skill_overlay",
    "set_overlay_state", "set_skill_status",
]
