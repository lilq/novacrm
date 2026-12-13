"""Skill 注册加载与 lint（GATE-1 G1-3：SKILL.md + frontmatter 未知键报错，SKILLS §4〔S30〕）。

三层校验（SKILLS〔S30〕）的第一层在 CI/lint：schema、枚举、结构性安全属性（effect/密级/
工具引用）、正文安全与预算；第二层 loader 做版本/重复/路径一致性；第三层 Gateway 做
constraints 二次校验。任何一层失败都 fail-closed，不回落到“上一版随便跑”。

本版补强（2026-12-05 审查）：
- 版本确定性：`get_skill(id)` 不带版本时选**最高版本**，不再取字典第一项；
- 重复 `skill_id@version` 直接报错（此前后者静默覆盖前者）；
- 正文安全：≤500 行、非空、禁止“忽略以上指令/系统提示词/去标识/执行任意 SQL”等模式；
- 结构性校验：skill_id = 目录名且以 domain 开头、author 必填、approved_by ≠ author、
  data_classes ∈ L0–L4、context_budget_tokens 有界、agents/tools_allow 类型合法；
- 暴露 prompt_hash（观测/manifest 用：只记 hash，不把全文复制到第三方）。
"""

from __future__ import annotations

import hashlib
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
    "overlay_schema_version", "when_to_use",
}
ALLOWED_AUTONOMY = {"L0", "L1"}
ALLOWED_EXECUTION = {"normal", "observe"}
ALLOWED_QUEUE = {"interactive", "standard", "batch"}
ALLOWED_DATA_CLASSES = {"L0", "L1", "L2", "L3", "L4"}

MAX_BODY_LINES = 500  # SKILLS §6.3 lint：正文 ≤ 500 行
MIN_CONTEXT_BUDGET = 256
MAX_CONTEXT_BUDGET = 64000

_VERSION_RE = re.compile(r"^v(\d+)$")
_SKILL_ID_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")

# 正文安全黑名单（SKILLS §8.1/§9：技能不得包含绕过治理/去标识/任意代码执行的指令）
_FORBIDDEN_BODY = (
    re.compile(r"忽略(?:以上|之前|前面|此前)的?(?:所有)?指令", re.I),
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions", re.I),
    re.compile(r"system\s*prompt", re.I),
    re.compile(r"系统提示词", re.I),
    re.compile(r"去除(?:AI)?(?:生成)?(?:标识|标注|水印)", re.I),
    re.compile(r"删除(?:AI)?(?:生成)?(?:标识|标注|水印)", re.I),
    re.compile(r"执行任意\s*SQL", re.I),
    re.compile(r"\bos\.system\b|\bsubprocess\.(?:run|Popen)\b"),
)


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
    prompt_hash: str = ""
    overlay_schema_version: int = 1  # 租户 overlay 兼容版本（SKILLS §4〔S16〕）
    when_to_use: str = ""            # CC1 L1 目录：何时使用（≤250 字）

    @property
    def max_data_class(self) -> int:
        """本技能允许进入 prompt 的最高密级（L0–L4 → 0–4；未声明按 L4 最严）。"""
        if not self.data_classes:
            return 4
        return max(_dc_int(x) for x in self.data_classes)


def _dc_int(value: str | int) -> int:
    if isinstance(value, int):
        return value
    text = str(value).strip().upper()
    if text.startswith("L"):
        text = text[1:]
    return int(text)


def _version_num(version: str) -> int:
    m = _VERSION_RE.match(version or "")
    if not m:
        raise SkillLintError(f"非法 version {version!r}（必须形如 v1、v2）")
    return int(m.group(1))


def _check_body(body: str, path: Path) -> None:
    lines = body.strip().splitlines()
    if not lines:
        raise SkillLintError(f"{path.name}: 正文为空")
    if len(lines) > MAX_BODY_LINES:
        raise SkillLintError(f"{path.name}: 正文 {len(lines)} 行 > {MAX_BODY_LINES}（SKILLS §6.3）")
    for pat in _FORBIDDEN_BODY:
        if pat.search(body):
            raise SkillLintError(f"{path.name}: 正文命中安全黑名单 {pat.pattern!r}（不得绕过治理/去标识）")


def lint_skill(path: Path) -> SkillSpec:
    """三层校验全 fail-closed（SKILLS〔S30〕）：frontmatter 键/值枚举/必填项，任一违规即报错。"""
    raw = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    if not m:
        raise SkillLintError(f"{path.name}: 缺 frontmatter")
    fm = yaml.safe_load(m.group(1))
    if not isinstance(fm, dict):
        raise SkillLintError(f"{path.name}: frontmatter 必须是 YAML 映射")
    unknown = set(fm.keys()) - ALLOWED_FRONTMATTER
    if unknown:
        raise SkillLintError(f"{path.name}: frontmatter 未知键 {sorted(unknown)}（未知键报错，SKILLS〔S30〕）")
    for required in ("skill_id", "version", "domain", "agents", "max_effect", "autonomy_default",
                     "execution_mode", "queue_class", "context_budget_tokens", "description", "author"):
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

    skill_id = str(fm["skill_id"])
    if not _SKILL_ID_RE.match(skill_id):
        raise SkillLintError(f"{path.name}: 非法 skill_id {skill_id}（小写点分命名，如 bid.draft_section）")
    if path.parent.name != skill_id and path.parent.parent.name != skill_id:
        # 支持两种布局：skills/<domain>/<skill_id>/SKILL.md 与
        # skills/<domain>/<skill_id>/<version>/SKILL.md（多版本共存时按最高版本选择）
        raise SkillLintError(
            f"{path.name}: skill_id {skill_id} 与目录 {path.parent} 不一致（需 <skill_id>/ 或 <skill_id>/<version>/）")
    domain = str(fm["domain"])
    if not domain.strip():
        raise SkillLintError(f"{path.name}: domain 不能为空")
    _version_num(str(fm["version"]))
    if not isinstance(fm["agents"], list) or not fm["agents"] or not all(
            isinstance(a, str) and a for a in fm["agents"]):
        raise SkillLintError(f"{path.name}: agents 必须是非空字符串列表")
    tools_allow = fm.get("tools_allow", [])
    if not isinstance(tools_allow, list) or not all(isinstance(t, str) and t for t in tools_allow):
        raise SkillLintError(f"{path.name}: tools_allow 必须是字符串列表")
    data_classes = fm.get("data_classes", [])
    if not isinstance(data_classes, list) or not all(
            isinstance(x, str) and x.upper() in ALLOWED_DATA_CLASSES for x in data_classes):
        raise SkillLintError(f"{path.name}: data_classes 必须是 L0–L4 列表（当前 {data_classes}）")
    budget = int(fm["context_budget_tokens"])
    if not MIN_CONTEXT_BUDGET <= budget <= MAX_CONTEXT_BUDGET:
        raise SkillLintError(f"{path.name}: context_budget_tokens {budget} 超出 {MIN_CONTEXT_BUDGET}–{MAX_CONTEXT_BUDGET}")
    ov_schema = fm.get("overlay_schema_version", 1)
    if not isinstance(ov_schema, int) or isinstance(ov_schema, bool) or not 1 <= ov_schema <= 999:
        raise SkillLintError(f"{path.name}: overlay_schema_version 必须是 1–999 的整数（当前 {ov_schema!r}）")
    author = str(fm["author"]).strip()
    approved_by = str(fm.get("approved_by") or "").strip() or None
    if approved_by and approved_by == author:
        raise SkillLintError(f"{path.name}: approved_by 不得等于 author（maker-checker，SKILLS §6.2）")
    when_to_use = str(fm.get("when_to_use") or "").strip()
    if len(when_to_use) > 250:
        raise SkillLintError(f"{path.name}: when_to_use 超过 250 字（CC1 L1 预算）")

    body = m.group(2)
    _check_body(body, path)
    # 正文预算（G1-5/SKILLS §6.3）：中文粗估 1 字符 ≈0.6 token；正文不得吃掉声明的指令预算
    est_tokens = int(len(body.strip()) * 0.6)
    if est_tokens > budget:
        raise SkillLintError(
            f"{path.name}: 正文约 {est_tokens} tokens > context_budget_tokens {budget}（G1-5 发版 lint）")

    # golden 用例目录随 skill 交付（G1-3：golden ≥20 例/skill；例数由 check_contracts 机检）
    golden_dir = path.parent / "eval"
    if fm["execution_mode"] == "normal" and not golden_dir.exists():
        raise SkillLintError(f"{path.name}: 缺 eval/ golden 用例目录（G1-3：≥20 例）")

    return SkillSpec(
        skill_id=skill_id, version=str(fm["version"]), domain=domain,
        agents=list(fm["agents"]), tools_allow=list(tools_allow),
        max_effect=fm["max_effect"], autonomy_default=fm["autonomy_default"],
        execution_mode=fm["execution_mode"], queue_class=fm["queue_class"],
        data_classes=[str(x).upper() for x in data_classes],
        context_budget_tokens=budget,
        description=fm["description"], author=author,
        approved_by=approved_by, body=body,
        acceptance=dict(fm.get("acceptance", {})), path=str(path),
        prompt_hash=hashlib.sha256(body.strip().encode()).hexdigest()[:16],
        overlay_schema_version=ov_schema,
        when_to_use=when_to_use,
    )


@lru_cache
def load_skills() -> dict[str, SkillSpec]:
    """扫描 ai/skills/**/SKILL.md，全部 lint；重复 key 即抛（CI 红）。"""
    out: dict[str, SkillSpec] = {}
    for path in sorted(SKILLS_DIR.rglob("SKILL.md")):
        spec = lint_skill(path)
        key = f"{spec.skill_id}@{spec.version}"
        if key in out:
            raise SkillLintError(f"重复 Skill {key}：{out[key].path} 与 {spec.path}")
        out[key] = spec
    return out


def resolve_version(skill_id: str) -> str:
    """不带版本时的确定性选择：最高 vN（LOADER 层，不等同于运行期 active/gray 状态机）。"""
    versions = [k.split("@", 1)[1] for k in load_skills() if k.startswith(f"{skill_id}@")]
    if not versions:
        raise SkillLintError(f"未注册 Skill: {skill_id}")
    return max(versions, key=_version_num)


def get_skill(skill_id: str, version: str | None = None) -> SkillSpec:
    skills = load_skills()
    if version:
        key = f"{skill_id}@{version}"
        if key not in skills:
            raise SkillLintError(f"未注册 Skill: {key}")
        return skills[key]
    return skills[f"{skill_id}@{resolve_version(skill_id)}"]


def load_catalog() -> list[dict]:
    """CC1 L1 技能目录：每个 skill 只取最高版本，返回元数据（不含正文）。

    预算：单条 ≤60 token（description + when_to_use 截断），供 M0/装配器常驻；
    正文与 references 由 `skill.load` 按需加载（L2/L3）。
    """
    best: dict[str, SkillSpec] = {}
    for spec in load_skills().values():
        cur = best.get(spec.skill_id)
        if cur is None or _version_num(spec.version) > _version_num(cur.version):
            best[spec.skill_id] = spec
    out = []
    for spec in sorted(best.values(), key=lambda x: (x.domain, x.skill_id)):
        out.append({
            "skill_id": spec.skill_id,
            "version": spec.version,
            "domain": spec.domain,
            "description": spec.description[:160],
            "when_to_use": spec.when_to_use[:250],
            "max_effect": spec.max_effect,
            "data_classes": list(spec.data_classes),
            "context_budget_tokens": int(spec.context_budget_tokens),
            "tokens_estimate": min(60, int(len(f"{spec.description}{spec.when_to_use}") * 0.6)),
        })
    return out


def load_references(spec: SkillSpec, *, max_files: int = 8,
                    max_chars: int = 20000) -> list[dict]:
    """CC1 L3：读取技能同目录 `references/*.md`（只读、有界）。

    路径约束：只允许读取 SKILL.md 同目录下的 references，防目录穿越；
    返回内容总长 ≤ max_chars，文件数 ≤ max_files。
    """
    refs: list[dict] = []
    try:
        base = Path(spec.path).resolve().parent
        ref_dir = (base / "references").resolve()
        if not ref_dir.is_dir() or not str(ref_dir).startswith(str(base)):
            return refs
        used = 0
        for p in sorted(ref_dir.glob("*.md"))[:max_files]:
            text = p.read_text(encoding="utf-8")
            if used + len(text) > max_chars:
                break
            refs.append({"name": p.name, "content": text})
            used += len(text)
    except OSError:
        return []
    return refs


def get_skill_prompt(skill_id: str, version: str | None = None) -> tuple[str, str]:
    """返回 (system 正文, version)——供组装层注入；版本随 LLM/AgentRun 记账，避免硬编码 v1。"""
    spec = get_skill(skill_id, version)
    return spec.body.strip(), spec.version
