"""W3 Skill 生命周期注册表单测（状态选择 / overlay 只收窄 / 迁移规则）。"""
from ai.skill_loader import load_skills
from ai.skill_registry import (
    AiSkill,
    AiSkillOverlay,
    ResolvedSkill,
    SkillNotAvailable,
    SkillRegistryError,
    _check_transition,
    _choose_version,
    _overlay_compatible,
    _validate_patch,
)


def _row(skill_id: str, version: str, status: str, tenants: list[int] | None = None) -> AiSkill:
    return AiSkill(skill_id=skill_id, version=version, domain="test",
                   agents=["a3_project"], status=status, gray_tenants=tenants or [])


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
