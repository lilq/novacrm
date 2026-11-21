"""Skill 注册加载与 lint（GATE-1 G1-3：SKILL.md + frontmatter 未知键报错，SKILLS §4〔S30〕）。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

SKILLS_DIR = Path(__file__).resolve().parent / "skills"

# frontmatter 允许键（SKILLS §4；未知键报错而非忽略）
ALLOWED_FRONTMATTER = {
    "skill_id", "version", "domain", "agents", "tools_allow", "max_effect",
    "autonomy_default", "execution_mode", "queue_class", "data_classes",
    "context_budget_tokens", "acceptance", "description", "author", "approved_by",
}
ALLOWED_AUTONOMY = {"L0", "L1"}
ALLOWED_EXECUTION = {"normal", "observe"}
ALLOWED_QUEUE = {"interactive", "standard", "batch"}


class SkillLintError(Exception):
    pass


@dataclass
class SkillSpec:
    skill_id: str
    version: str
    domain: str
    agents: list[str]
    tools_allow: list[str]
    max_effect: str
    autonomy_default: str
    execution_mode: str
    queue_class: str
    data_classes: list[str]
    context_budget_tokens: int
    description: str
    author: str
    approved_by: str | None
    body: str
    path: str
    acceptance: dict = field(default_factory=dict)


def lint_skill(path: Path) -> SkillSpec:
    """三层校验全 fail-closed（SKILLS〔S30〕）：frontmatter 键/值枚举/必填项，任一违规即报错。"""
    raw = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    if not m:
        raise SkillLintError(f"{path.name}: 缺 frontmatter")
    fm = yaml.safe_load(m.group(1))
    unknown = set(fm.keys()) - ALLOWED_FRONTMATTER
    if unknown:
        raise SkillLintError(f"{path.name}: frontmatter 未知键 {sorted(unknown)}（未知键报错，SKILLS〔S30〕）")
    for required in ("skill_id", "version", "domain", "agents", "max_effect", "autonomy_default",
                     "execution_mode", "queue_class", "context_budget_tokens", "description"):
        if fm.get(required) in (None, ""):
            raise SkillLintError(f"{path.name}: 缺必填键 {required}")
    if fm["autonomy_default"] not in ALLOWED_AUTONOMY:
        raise SkillLintError(f"{path.name}: 非法 autonomy_default {fm['autonomy_default']}（L0|L1）")
    if fm["execution_mode"] not in ALLOWED_EXECUTION:
        raise SkillLintError(f"{path.name}: 非法 execution_mode {fm['execution_mode']}（normal|observe）")
    if fm["queue_class"] not in ALLOWED_QUEUE:
        raise SkillLintError(f"{path.name}: 非法 queue_class {fm['queue_class']}")
    from ai.contracts import EFFECTS

    if fm["max_effect"] not in EFFECTS:
        raise SkillLintError(f"{path.name}: 非法 max_effect {fm['max_effect']}（权威枚举 {EFFECTS}）")
    # author ≠ approved（maker-checker，SKILLS §6.2；发布流程中 approved_by 由第二人签署）
    golden_dir = path.parent / "eval"
    if fm["execution_mode"] == "normal" and not golden_dir.exists():
        # golden 用例目录随 skill 交付（G1-3：golden ≥20 例/skill）
        raise SkillLintError(f"{path.name}: 缺 eval/ golden 用例目录（G1-3：≥20 例）")
    return SkillSpec(
        skill_id=fm["skill_id"], version=fm["version"], domain=fm["domain"],
        agents=list(fm["agents"]), tools_allow=list(fm.get("tools_allow", [])),
        max_effect=fm["max_effect"], autonomy_default=fm["autonomy_default"],
        execution_mode=fm["execution_mode"], queue_class=fm["queue_class"],
        data_classes=list(fm.get("data_classes", [])),
        context_budget_tokens=int(fm["context_budget_tokens"]),
        description=fm["description"], author=fm.get("author", ""),
        approved_by=fm.get("approved_by"), body=m.group(2),
        acceptance=dict(fm.get("acceptance", {})), path=str(path),
    )


@lru_cache
def load_skills() -> dict[str, SkillSpec]:
    """扫描 ai/skills/**/SKILL.md，全部 lint；失败即抛（CI 红）。"""
    out: dict[str, SkillSpec] = {}
    for path in sorted(SKILLS_DIR.rglob("SKILL.md")):
        spec = lint_skill(path)
        out[f"{spec.skill_id}@{spec.version}"] = spec
    return out


def get_skill(skill_id: str, version: str | None = None) -> SkillSpec:
    skills = load_skills()
    if version:
        key = f"{skill_id}@{version}"
        if key not in skills:
            raise SkillLintError(f"未注册 Skill: {key}")
        return skills[key]
    matches = [v for k, v in skills.items() if k.startswith(f"{skill_id}@")]
    if not matches:
        raise SkillLintError(f"未注册 Skill: {skill_id}")
    return matches[0]
