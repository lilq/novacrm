"""W3 Skill 生命周期注册表单测（状态选择 / overlay 只收窄 / 迁移规则）。

EV2 起 `_choose_version` 带 body_hash 强校验：`_row` 统一按镜像正文登记哈希，
漂移/缺哈希的负例走 `test_body_drift_*` 专项。
"""
import hashlib

from ai.skill_loader import load_skills
from ai.skill_registry import (
    AiSkill,
    AiSkillOverlay,
    ResolvedSkill,
    SkillNotAvailable,
    SkillRegistryError,
    _assert_body_consistent,
    _assert_publishable,
    _body_digest,
    _check_transition,
    _choose_version,
    _overlay_compatible,
    _validate_patch,
)


_UNSET = object()


def _row(skill_id: str, version: str, status: str, tenants: list[int] | None = None,
         body_hash=_UNSET) -> AiSkill:
    if body_hash is _UNSET:
        spec = load_skills().get(f"{skill_id}@{version}")
        body_hash = _body_digest(spec.body) if spec else None
    return AiSkill(skill_id=skill_id, version=version, domain="test",
                   agents=["a3_project"], status=status, gray_tenants=tenants or [],
                   body_hash=body_hash)


def test_active_version_selected():
    specs = load_skills()
    spec, state, gray = _choose_version(
        [_row("project.capture", "v1", "active")], specs, tenant_id=1, requested_version=None)
    assert spec.skill_id == "project.capture"
    assert state == "active" and gray is False


def test_gray_only_for_whitelisted_tenant():
    specs = load_skills()
    rows = [_row("project.capture", "v1", "gray", [2])]
    spec, state, gray = _choose_version(rows, specs, tenant_id=2, requested_version=None)
    assert state == "gray" and gray is True
    try:
        _choose_version(rows, specs, tenant_id=1, requested_version=None)
    except SkillNotAvailable as exc:
        assert exc.code == "SKILL.NOT_ACTIVE"
    else:
        raise AssertionError("非灰度租户不得装配 gray 版本")


def test_candidate_and_quarantine_fail_closed():
    specs = load_skills()
    try:
        _choose_version([_row("project.capture", "v1", "candidate")], specs, 1, None)
    except SkillNotAvailable as exc:
        assert exc.code == "SKILL.NOT_ACTIVE"
    else:
        raise AssertionError("candidate 不参与运行")

    try:
        _choose_version([_row("project.capture", "v1", "quarantined")], specs, 1, None)
    except SkillNotAvailable as exc:
        assert exc.code == "SKILL.QUARANTINED"
    else:
        raise AssertionError("quarantined 必须拒绝")


def test_explicit_deprecated_allowed_for_inflight_run():
    specs = load_skills()
    spec, state, _ = _choose_version(
        [_row("project.capture", "v1", "deprecated")], specs, 1, requested_version="v1")
    assert spec.version == "v1" and state == "deprecated"


def test_overlay_only_tightens():
    specs = load_skills()
    read_skill = specs["qa.nl2sql@v1"]  # max_effect=READ, autonomy=L0
    try:
        _validate_patch(read_skill, {"max_effect": "CONFIRM_WRITE"})
    except SkillRegistryError as exc:
        assert exc.code == "SKILL.OVERLAY_WIDEN"
    else:
        raise AssertionError("max_effect 放宽必须拒绝")

    try:
        _validate_patch(read_skill, {"autonomy": "L1"})
    except SkillRegistryError as exc:
        assert exc.code == "SKILL.OVERLAY_WIDEN"
    else:
        raise AssertionError("autonomy 放宽必须拒绝")

    assert _validate_patch(read_skill, {"max_effect": "FORBIDDEN"}) == {"max_effect": "FORBIDDEN"}
    assert _validate_patch(read_skill, {"disable": True}) == {"disable": True}
    try:
        _validate_patch(read_skill, {"body": "覆盖正文"})
    except SkillRegistryError as exc:
        assert exc.code == "SKILL.OVERLAY_KEY"
    else:
        raise AssertionError("白名单外键必须拒绝")


def test_overlay_context_vars_rejects_newline():
    specs = load_skills()
    spec = specs["qa.nl2sql@v1"]
    try:
        _validate_patch(spec, {"context_vars": {"slogan": "第一行\n第二行"}})
    except SkillRegistryError as exc:
        assert exc.code == "SKILL.OVERLAY_INVALID"
    else:
        raise AssertionError("context_vars 含换行必须拒绝")


def test_resolved_tools_allow_subtracts_denied():
    spec = load_skills()["project.capture@v1"]
    resolved = ResolvedSkill(spec=spec, version=spec.version, body=spec.body, state="active",
                             gray=False, disabled=False, max_effect=spec.max_effect,
                             autonomy=spec.autonomy_default, denied_tools=(),
                             overlay_id=None, overlay_state=None)
    assert resolved.tools_allow == spec.tools_allow or spec.tools_allow == []
    assert ResolvedSkill(
        spec=spec, version=spec.version, body=spec.body, state="active", gray=False,
        disabled=False, max_effect=spec.max_effect, autonomy=spec.autonomy_default,
        denied_tools=tuple(spec.tools_allow), overlay_id=1, overlay_state="effective",
    ).tools_allow == []


def test_status_transition_matrix():
    _check_transition("candidate", "gray")
    _check_transition("gray", "active")
    _check_transition("active", "deprecated")
    _check_transition("quarantined", "active")
    for old, new in (("candidate", "active"), ("retired", "active"), ("draft", "gray")):
        try:
            _check_transition(old, new)
        except SkillRegistryError as exc:
            assert exc.code == "SKILL.TRANSITION"
        else:
            raise AssertionError(f"{old} → {new} 必须拒绝")


def test_overlay_schema_compatibility():
    spec = load_skills()["qa.nl2sql@v1"]
    assert _overlay_compatible(spec, AiSkillOverlay(overlay_schema_version=1))
    assert not _overlay_compatible(spec, AiSkillOverlay(overlay_schema_version=2))


# ── EV2 发布/装配哈希强校验 ────────────────────────────────────────────────

def test_body_drift_rejected_on_choose():
    """装配路径：DB 行哈希与镜像正文不一致 → fail-closed（镜像旧版本成因）。"""
    spec = load_skills()["project.capture@v1"]
    drifted = _row("project.capture", "v1", "active", body_hash="0" * 64)
    try:
        _choose_version([drifted], load_skills(), tenant_id=1, requested_version=None)
    except SkillNotAvailable as exc:
        assert exc.code == "SKILL.BODY_DRIFT" and "漂移" in str(exc)
    else:
        raise AssertionError("正文哈希漂移不得装配")


def test_body_hash_missing_rejected():
    """装配路径：行未登记哈希（未经 sync_registry）→ fail-closed。"""
    spec = load_skills()["project.capture@v1"]
    row = _row("project.capture", "v1", "active", body_hash=None)
    try:
        _assert_body_consistent(row, spec)
    except SkillNotAvailable as exc:
        assert exc.code == "SKILL.BODY_HASH_MISSING"
    else:
        raise AssertionError("未登记哈希不得装配")


def test_body_drift_rejected_on_explicit_version():
    """显式版本（在途 run/Plan 装配 deprecated）同样受 EV2 约束。"""
    specs = load_skills()
    drifted = _row("project.capture", "v1", "deprecated", body_hash="f" * 64)
    try:
        _choose_version([drifted], specs, tenant_id=1, requested_version="v1")
    except SkillNotAvailable as exc:
        assert exc.code == "SKILL.BODY_DRIFT"
    else:
        raise AssertionError("显式版本哈希漂移不得装配")


def test_publish_body_drift_rejected():
    """发布路径：gray/active 迁移前 DB 行哈希必须与镜像一致（热修未入库成因）。"""
    spec = load_skills()["project.capture@v1"]
    drifted = _row("project.capture", "v1", "candidate", body_hash="0" * 64)
    try:
        _assert_publishable(drifted, spec)
    except SkillNotAvailable as exc:
        assert exc.code == "SKILL.BODY_DRIFT"
    else:
        raise AssertionError("漂移正文不得发布")
    ok = _row("project.capture", "v1", "candidate")
    assert _assert_publishable(ok, spec) == _body_digest(spec.body)


def test_body_digest_matches_sync_registry_write():
    """EV2 基准口径与 sync_registry 写入（_spec_row）一致，否则全体误报漂移。"""
    spec = load_skills()["project.capture@v1"]
    from ai.skill_registry import _spec_row
    assert _spec_row(spec, "candidate", None).body_hash == _body_digest(spec.body)


def test_sync_registry_upgrade_version_goes_candidate_not_active(monkeypatch):
    """回归（业务演练发现）：Git 升版本后旧版本文件被替换（只留 v2），DB 已有 v1 行——
    sync 必须把 v2 落 candidate 走发布链，不得误设 active（撞 uq_ai_skill_active 且绕过门禁）。"""
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    import ai.skill_registry as reg
    from ai.skill_loader import load_skills

    spec = load_skills()["memory.extract@v2"]
    monkeypatch.setattr(reg, "load_skills", lambda: {"memory.extract@v2": spec})
    session = MagicMock()

    class _ExistingRow:
        skill_id, version = "memory.extract", "v1"

    async def _exec(stmt, *a, **kw):
        res = MagicMock()
        res.scalars.return_value.all.return_value = [_ExistingRow()]
        return res

    session.execute = AsyncMock(side_effect=_exec)
    added = []
    session.add = lambda obj: added.append(obj)
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    out = asyncio.run(reg.sync_registry(session))
    assert out["inserted"] == 1 and len(added) == 1, out
    assert added[0].status == "candidate", f"新版本必须 candidate（实际 {added[0].status}）"
    assert added[0].version == "v2"


def test_sync_registry_first_import_still_active(monkeypatch):
    """真首次入库（DB 无该 skill 任何行）保持现有行为：最高版本 active。"""
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    import ai.skill_registry as reg
    from ai.skill_loader import load_skills

    spec = load_skills()["memory.extract@v2"]
    monkeypatch.setattr(reg, "load_skills", lambda: {"memory.extract@v2": spec})
    session = MagicMock()

    async def _exec(stmt, *a, **kw):
        res = MagicMock()
        res.scalars.return_value.all.return_value = []  # DB 无任何行
        return res

    session.execute = AsyncMock(side_effect=_exec)
    added = []
    session.add = lambda obj: added.append(obj)
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    out = asyncio.run(reg.sync_registry(session))
    assert added and added[0].status == "active", "真首次入库仍应 active（现行为不变）"
