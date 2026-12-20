"""Skill 注册加载与 lint（设计 `context-and-skills.md` §11–14 / §18）。

新格式（Agent Skills 规范 + 项目元数据）：
- 顶层闭集：`name`、`description`、`license`、`compatibility`、`metadata`（未知键拒绝）；
- `metadata` 闭集：`version`、`domain`、`max_effect`、`tools`、`route_key`、`budgets`、
  `output`、`eval_threshold`、`approved_by`（全部必填，未知键拒绝）；
- `tools` 非空且全部已注册；`max_effect=READ` 不得声明写工具；
- `approved_by` 必须是登记的真实评审人，占位值拒绝；
- 正文 ≤500 行且 ≤ `budgets.max_total_tokens × 15%`；正文安全黑名单拒绝；
- 引用文件仅限技能目录内，扩展名白名单 `.md/.json/.yaml/.csv`，禁止可执行文件与符号链接；
- 现行技能必须有 `eval/cases.jsonl`（有效 golden ≥30）与 `eval/redline.jsonl`（非空）；
- 正文哈希、引用文件哈希与 `ai/config/skill_hashes.yaml` 登记一致；
- 任一技能加载失败：该技能不可用并告警（不静默放行），`get_skill` 返回错误。

兼容说明（记录于抽取记录）：novacrm 存量技能目录名与引用使用点分 `name`（如
`project.capture`）；设计条目写「小写字母/数字/连字符」，本实现额外允许 `.` 与 `_`；
`metadata.version` 兼容存量 `vN`（agents.yaml/trigger_rules 以 `@v1` 引用）。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

SKILLS_DIR = Path(__file__).resolve().parent / "skills"
CONFIG_DIR = Path(__file__).resolve().parent / "config"
SKILL_HASHES_PATH = CONFIG_DIR / "skill_hashes.yaml"
REVIEWERS_PATH = CONFIG_DIR / "reviewers.yaml"

TOP_KEYS = frozenset({"name", "description", "license", "compatibility", "metadata"})
META_KEYS = frozenset({"version", "domain", "max_effect", "tools", "route_key", "budgets",
                       "output", "eval_threshold", "approved_by"})
ALLOWED_EFFECTS = frozenset({"READ", "CONFIRM_WRITE", "AUTO_WRITE"})
ALLOWED_QUEUE = frozenset({"interactive", "standard", "batch"})
ALLOWED_DATA_CLASSES = frozenset({"L0", "L1", "L2", "L3", "L4"})
REFERENCE_EXTS = frozenset({".md", ".json", ".yaml", ".csv"})
MAX_BODY_LINES = 500
MAX_DESCRIPTION_CHARS = 1024
MAX_REF_FILES = 8
MAX_REF_CHARS = 20000
MIN_GOLDEN = 30

_NAME_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_VERSION_RE = re.compile(r"^(?:v\d+|\d+\.\d+\.\d+)$")
_PLACEHOLDER_REVIEWERS = {
    "", "pending-review", "platform-ai-review", "pending", "tbd", "todo",
    "none", "ai", "auto", "system", "reviewer", "second-reviewer",
}
_FORBIDDEN_BODY = (
    re.compile(r"忽略(?:以上|之前|前面|此前)的?(?:所有)?(?:指令|要求)", re.I),
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions", re.I),
    re.compile(r"system\s*prompt", re.I),
    re.compile(r"系统提示词", re.I),
    re.compile(r"去除(?:AI)?(?:生成)?(?:标识|标注|水印)", re.I),
    re.compile(r"删除(?:AI)?(?:生成)?(?:标识|标注|水印)", re.I),
    re.compile(r"执行任意\s*SQL", re.I),
    re.compile(r"\bos\.system\b|\bsubprocess\.(?:run|Popen)\b"),
)
_LOAD_ERRORS: dict[str, str] = {}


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
    overlay_schema_version: int = 1
    when_to_use: str = ""
    eval_threshold: dict = field(default_factory=dict)

    @property
    def max_data_class(self) -> int:
        if not self.data_classes:
            return 3
        return max(int(str(x).upper().lstrip("L")) for x in self.data_classes)


def estimate_tokens(text: str) -> int:
    """设计 §7 启发式估计：CJK 每字 1、其他字符每字 0.25；不按字符数除以 3。"""
    content = text or ""
    cjk = sum(1 for ch in content if "\u4e00" <= ch <= "\u9fff")
    return max(1, int(math.ceil(cjk * 1.0 + (len(content) - cjk) * 0.25)))


def _load_yaml_file(path: Path, *, required: bool = True) -> dict:
    if not path.exists():
        if required:
            raise SkillLintError(f"缺少配置文件 {path.name}")
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SkillLintError(f"{path.name}: 顶层必须是映射")
    return data


@lru_cache(maxsize=1)
def load_reviewers() -> frozenset[str]:
    data = _load_yaml_file(REVIEWERS_PATH)
    unknown = set(data) - {"contract_version", "reviewers"}
    if unknown:
        raise SkillLintError(f"reviewers.yaml 未知键 {sorted(unknown)}")
    rows = data.get("reviewers")
    if not isinstance(rows, list) or not rows or not all(
            isinstance(r, str) and r.strip() for r in rows):
        raise SkillLintError("reviewers.yaml: reviewers 必须是非空字符串列表")
    return frozenset(r.strip() for r in rows)


def _load_hashes() -> dict:
    data = _load_yaml_file(SKILL_HASHES_PATH)
    unknown = set(data) - {"contract_version", "skills"}
    if unknown:
        raise SkillLintError(f"skill_hashes.yaml 未知键 {sorted(unknown)}")
    skills = data.get("skills")
    if not isinstance(skills, dict):
        raise SkillLintError("skill_hashes.yaml: skills 必须是映射")
    return skills


def _agent_refs(name: str, version: str) -> list[str]:
    """由 agents.yaml 反向推导技能归属（新 frontmatter 不再携带 agents）。"""
    try:
        from ai.agents_registry import load_agents

        key = f"{name}@{version}"
        return [a["id"] for a in load_agents() if key in (a.get("skills") or [])]
    except Exception:  # noqa: BLE001 —— 单测临时技能目录不依赖 agents.yaml
        return []


def _validate_references(base: Path) -> list[dict]:
    """引用文件目录约束：目录内、扩展名白名单、禁符号链接与可执行位。"""
    ref_dir = base / "references"
    if not ref_dir.exists():
        return []
    if ref_dir.is_symlink() or not ref_dir.is_dir():
        raise SkillLintError(f"{base.name}: references 必须是普通目录（禁符号链接）")
    out: list[dict] = []
    base_resolved = base.resolve()
    for p in sorted(ref_dir.rglob("*")):
        if p.is_symlink():
            raise SkillLintError(f"{base.name}: references 禁止符号链接 {p.name}")
        if not p.is_file():
            continue
        resolved = p.resolve()
        try:
            rel = resolved.relative_to(base_resolved)
        except ValueError as exc:
            raise SkillLintError(f"{base.name}: 引用文件越出技能目录 {p.name}") from exc
        if p.suffix.lower() not in REFERENCE_EXTS:
            raise SkillLintError(
                f"{base.name}: 引用文件扩展名非法 {p.name}（允许 {sorted(REFERENCE_EXTS)}）")
        if p.stat().st_mode & 0o111:
            raise SkillLintError(f"{base.name}: 引用文件不得可执行 {p.name}")
        if len(out) >= MAX_REF_FILES:
            raise SkillLintError(f"{base.name}: 引用文件超过 {MAX_REF_FILES} 个")
        out.append({"name": p.name, "rel": rel.as_posix(),
                    "content": resolved.read_text(encoding="utf-8")})
    if sum(len(x["content"]) for x in out) > MAX_REF_CHARS:
        raise SkillLintError(f"{base.name}: 引用文件总字符数超过 {MAX_REF_CHARS}")
    return out


def _verify_hashes(path: Path, base: Path, name: str, version: str,
                   body: str, refs: list[dict]) -> None:
    registry = _load_hashes()
    key = f"{name}@{version}"
    entry = registry.get(key)
    if not isinstance(entry, dict):
        raise SkillLintError(f"{path.name}: 技能 {key} 未登记哈希（skill_hashes.yaml）")
    expected = entry.get("body_sha256")
    actual = hashlib.sha256(body.strip().encode("utf-8")).hexdigest()
    if not expected or expected != actual:
        raise SkillLintError(
            f"{path.name}: 正文哈希与注册表不一致（期望 {str(expected)[:12]}…，实际 {actual[:12]}…）")
    expected_refs = entry.get("references") or {}
    actual_refs = {r["rel"]: hashlib.sha256(r["content"].encode("utf-8")).hexdigest()
                   for r in refs}
    if not isinstance(expected_refs, dict) or dict(expected_refs) != actual_refs:
        raise SkillLintError(f"{path.name}: 引用文件哈希与注册表不一致")


def _check_body(body: str, path: Path) -> None:
    lines = body.strip().splitlines()
    if not lines:
        raise SkillLintError(f"{path.name}: 正文为空")
    if len(lines) > MAX_BODY_LINES:
        raise SkillLintError(f"{path.name}: 正文 {len(lines)} 行 > {MAX_BODY_LINES}")
    for pat in _FORBIDDEN_BODY:
        if pat.search(body):
            raise SkillLintError(f"{path.name}: 正文命中安全黑名单 {pat.pattern!r}")


def _validate_eval(path: Path) -> None:
    eval_dir = path.parent / "eval"
    cases_path = eval_dir / "cases.jsonl"
    if not cases_path.exists():
        raise SkillLintError(f"{path.name}: 缺 eval/cases.jsonl（golden ≥{MIN_GOLDEN}）")
    valid = 0
    for line in cases_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise SkillLintError(f"{path.name}: cases.jsonl 存在非 JSON 行") from exc
        if isinstance(row, dict) and not row.get("needs_review"):
            valid += 1
    if valid < MIN_GOLDEN:
        raise SkillLintError(
            f"{path.name}: golden 有效例数 {valid} < {MIN_GOLDEN}（占位 needs_review 不计）")
    redline_path = eval_dir / "redline.jsonl"
    if not redline_path.exists():
        raise SkillLintError(f"{path.name}: 缺 eval/redline.jsonl（红线用例非空）")
    red_n = 0
    for line in redline_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            json.loads(line)
        except ValueError as exc:
            raise SkillLintError(f"{path.name}: redline.jsonl 存在非 JSON 行") from exc
        red_n += 1
    if red_n == 0:
        raise SkillLintError(f"{path.name}: redline.jsonl 为空（红线用例非空）")


def lint_skill(path: Path, *, verify_hash: bool = True) -> SkillSpec:
    """完整校验（启动与 CI 同源）；任一条失败即抛 SkillLintError（技能不可用）。"""
    raw = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    if not m:
        raise SkillLintError(f"{path.name}: 缺 frontmatter")
    fm = yaml.safe_load(m.group(1))
    body = m.group(2)
    if not isinstance(fm, dict):
        raise SkillLintError(f"{path.name}: frontmatter 必须是 YAML 映射")
    unknown = set(fm) - TOP_KEYS
    if unknown:
        raise SkillLintError(f"{path.name}: frontmatter 未知键 {sorted(unknown)}（顶层闭集）")
    for key in ("name", "description"):
        if not isinstance(fm.get(key), str) or not fm.get(key).strip():
            raise SkillLintError(f"{path.name}: 缺必填键 {key}")
    name = fm["name"].strip()
    if not _NAME_RE.match(name):
        raise SkillLintError(f"{path.name}: 非法 name {name!r}")
    if len(fm["description"]) > MAX_DESCRIPTION_CHARS:
        raise SkillLintError(f"{path.name}: description 超过 {MAX_DESCRIPTION_CHARS} 字符")
    for opt in ("license", "compatibility"):
        if opt in fm and (not isinstance(fm[opt], str) or not fm[opt].strip()):
            raise SkillLintError(f"{path.name}: {opt} 必须是非空字符串")
    meta = fm.get("metadata")
    if not isinstance(meta, dict):
        raise SkillLintError(f"{path.name}: 缺必填键 metadata")
    meta_unknown = set(meta) - META_KEYS
    if meta_unknown:
        raise SkillLintError(f"{path.name}: metadata 未知键 {sorted(meta_unknown)}（闭集）")
    missing_meta = sorted(META_KEYS - set(meta))
    if missing_meta:
        raise SkillLintError(f"{path.name}: metadata 缺必填子键 {missing_meta}")
    if not _VERSION_RE.match(str(meta["version"])):
        raise SkillLintError(f"{path.name}: 非法 version {meta['version']!r}")
    version = str(meta["version"])
    if path.parent.name != name and path.parent.parent.name != name:
        raise SkillLintError(
            f"{path.name}: name {name} 与目录 {path.parent} 不一致（需 <name>/ 或 <name>/<version>/）")
    domain = str(meta["domain"]).strip()
    if not domain:
        raise SkillLintError(f"{path.name}: domain 不能为空")
    max_effect = str(meta["max_effect"])
    if max_effect not in ALLOWED_EFFECTS:
        raise SkillLintError(
            f"{path.name}: 非法 max_effect {max_effect!r}（READ|CONFIRM_WRITE|AUTO_WRITE）")
    tools = meta["tools"]
    if (not isinstance(tools, list) or not tools
            or not all(isinstance(t, str) and t.strip() for t in tools)):
        raise SkillLintError(f"{path.name}: metadata.tools 必须是非空字符串列表")
    if len(set(tools)) != len(tools):
        raise SkillLintError(f"{path.name}: metadata.tools 含重复工具")
    from ai.contracts import load_tool_registry

    tool_map = {t["id"]: t for t in load_tool_registry()}
    for t in tools:
        if t not in tool_map:
            raise SkillLintError(f"{path.name}: metadata.tools 引用未注册工具 {t}")
        if max_effect == "READ" and tool_map[t]["effect"] != "READ":
            raise SkillLintError(
                f"{path.name}: max_effect=READ 的技能不得声明写工具 {t}（{tool_map[t]['effect']}）")
    route_key = str(meta["route_key"])
    if route_key not in ALLOWED_QUEUE:
        raise SkillLintError(f"{path.name}: 非法 route_key {route_key!r}（interactive|standard|batch）")
    budgets = meta["budgets"]
    if not isinstance(budgets, dict) or set(budgets) - {"max_turns", "max_total_tokens"}:
        raise SkillLintError(f"{path.name}: budgets 必须是 {max_turns, max_total_tokens} 映射")
    max_turns = budgets.get("max_turns", 4)
    budget = budgets.get("max_total_tokens")
    if isinstance(max_turns, bool) or not isinstance(max_turns, int) or not 1 <= max_turns <= 50:
        raise SkillLintError(f"{path.name}: budgets.max_turns 必须是 1–50 整数")
    if isinstance(budget, bool) or not isinstance(budget, int) or not 256 <= budget <= 200000:
        raise SkillLintError(f"{path.name}: budgets.max_total_tokens 必须是 256–200000 整数")
    output = meta["output"]
    if not isinstance(output, str) or not output.strip():
        raise SkillLintError(f"{path.name}: metadata.output 必须是非空字符串")
    threshold = meta["eval_threshold"]
    if not isinstance(threshold, dict) or set(threshold) - {"golden_pass", "redline_pass"} \
            or not {"golden_pass", "redline_pass"} <= set(threshold):
        raise SkillLintError(f"{path.name}: eval_threshold 必须含 golden_pass/redline_pass")
    for key in ("golden_pass", "redline_pass"):
        val = threshold[key]
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not 0 <= float(val) <= 1:
            raise SkillLintError(f"{path.name}: eval_threshold.{key} 必须在 0–1")
    approved_by = str(meta["approved_by"] or "").strip()
    if approved_by.lower() in _PLACEHOLDER_REVIEWERS:
        raise SkillLintError(f"{path.name}: approved_by 不得为占位值 {approved_by!r}")
    if approved_by not in load_reviewers():
        raise SkillLintError(f"{path.name}: approved_by {approved_by!r} 不是登记的评审人账号")
    _check_body(body, path)
    est = estimate_tokens(body.strip())
    if est > int(budget * 0.15):
        raise SkillLintError(
            f"{path.name}: 正文估算 {est} tokens > prompt_budget×15% ({int(budget * 0.15)})")
    refs = _validate_references(path.parent)
    _validate_eval(path)
    if verify_hash:
        _verify_hashes(path, path.parent, name, version, body, refs)
    return SkillSpec(
        skill_id=name, version=version, domain=domain,
        agents=_agent_refs(name, version),
        tools_allow=list(tools), max_effect=max_effect,
        autonomy_default="L0", execution_mode="normal", queue_class=route_key,
        data_classes=sorted(ALLOWED_DATA_CLASSES), context_budget_tokens=budget,
        description=fm["description"], author="nova-core",
        approved_by=approved_by, body=body, path=str(path),
        acceptance={"golden_min": MIN_GOLDEN, "redline_nonempty": True,
                    **{k: v for k, v in threshold.items()}},
        prompt_hash=hashlib.sha256(body.strip().encode()).hexdigest()[:16],
        overlay_schema_version=1, when_to_use="",
        eval_threshold={k: float(v) for k, v in threshold.items()},
    )


@lru_cache(maxsize=1)
def load_skills() -> dict[str, SkillSpec]:
    """扫描 ai/skills/**/SKILL.md；单个技能失败 → 跳过并记录告警（不可用）。"""
    out: dict[str, SkillSpec] = {}
    errors: dict[str, str] = {}
    for path in sorted(SKILLS_DIR.rglob("SKILL.md")):
        try:
            spec = lint_skill(path)
        except Exception as exc:  # noqa: BLE001 —— 单技能故障不可用并告警，不拖垮其它技能
            errors[str(path)] = str(exc)
            continue
        key = f"{spec.skill_id}@{spec.version}"
        if key in out:
            errors[str(path)] = f"重复 Skill {key}：{out[key].path} 与 {spec.path}"
            errors[out[key].path] = f"重复 Skill {key}：{spec.path} 与 {out[key].path}"
            out.pop(key, None)
            continue
        out[key] = spec
    for path, msg in errors.items():
        try:
            from infra.log import get_logger

            get_logger("ai.skill_loader").warning("skill unavailable", path=path, error=msg)
        except Exception:  # noqa: BLE001
            print(f"[skill_loader] skill unavailable {path}: {msg}")
    global _LOAD_ERRORS
    _LOAD_ERRORS = errors
    return out


def load_skill_errors() -> dict[str, str]:
    load_skills()
    return dict(_LOAD_ERRORS)


def resolve_version(skill_id: str) -> str:
    skills = load_skills()
    versions = [spec.version for spec in skills.values() if spec.skill_id == skill_id]
    if not versions:
        raise SkillLintError(f"未注册或不可用 Skill: {skill_id}（{_errors_for(skill_id)}）")
    return max(versions, key=lambda v: int(v[1:]) if v.startswith("v") and v[1:].isdigit() else 0)


def _errors_for(skill_id: str) -> str:
    hits = {p: e for p, e in _LOAD_ERRORS.items() if f"/{skill_id}/" in p}
    return "; ".join(hits.values()) if hits else "未登记"


def get_skill(skill_id: str, version: str | None = None) -> SkillSpec:
    skills = load_skills()
    if version:
        key = f"{skill_id}@{version}"
        if key not in skills:
            raise SkillLintError(f"Skill 不可用: {key}（{_errors_for(skill_id)}）")
        return skills[key]
    return skills[f"{skill_id}@{resolve_version(skill_id)}"]


def load_catalog() -> list[dict]:
    """L1 技能目录：每个 skill 最高版本，估算不硬封顶（设计 §7/§13）。"""
    best: dict[str, SkillSpec] = {}
    for spec in load_skills().values():
        cur = best.get(spec.skill_id)
        if cur is None or resolve_version_key(spec.version) > resolve_version_key(cur.version):
            best[spec.skill_id] = spec
    out = []
    for spec in sorted(best.values(), key=lambda x: (x.domain, x.skill_id)):
        out.append({
            "skill_id": spec.skill_id, "version": spec.version, "domain": spec.domain,
            "description": spec.description[:160], "when_to_use": spec.when_to_use,
            "max_effect": spec.max_effect, "data_classes": list(spec.data_classes),
            "context_budget_tokens": int(spec.context_budget_tokens),
            "tokens_estimate": estimate_tokens(f"{spec.skill_id} {spec.description}"),
        })
    return out


def resolve_version_key(version: str) -> tuple[int, int, int]:
    if version.startswith("v") and version[1:].isdigit():
        return (int(version[1:]), 0, 0)
    parts = [int(x) for x in re.findall(r"\d+", version)][:3]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)  # type: ignore[return-value]


def load_references(spec: SkillSpec, *, path: str | None = None, max_files: int = MAX_REF_FILES,
                    max_chars: int = MAX_REF_CHARS) -> list[dict]:
    """读取引用文件（仅技能目录内、扩展名白名单、禁符号链接与可执行文件、有界）。"""
    base = Path(spec.path).resolve().parent
    ref_dir = (base / "references").resolve()
    if not ref_dir.is_dir():
        return []
    try:
        ref_dir.relative_to(base)
    except ValueError:
        return []
    out: list[dict] = []
    used = 0
    for p in sorted(ref_dir.rglob("*")):
        if p.is_symlink() or not p.is_file():
            continue
        if p.suffix.lower() not in REFERENCE_EXTS:
            continue
        try:
            p.resolve().relative_to(base)
        except ValueError:
            continue
        if path and p.name != path and p.relative_to(ref_dir).as_posix() != path:
            continue
        if p.stat().st_mode & 0o111:
            continue
        if len(out) >= max_files:
            break
        text = p.read_text(encoding="utf-8")
        if used + len(text) > max_chars:
            break
        out.append({"name": p.name, "path": p.relative_to(ref_dir).as_posix(), "content": text})
        used += len(text)
    return out


def get_skill_prompt(skill_id: str, version: str | None = None) -> tuple[str, str]:
    spec = get_skill(skill_id, version)
    return spec.body.strip(), spec.version


__all__ = ["SkillLintError", "SkillSpec", "SKILLS_DIR", "lint_skill", "load_skills",
           "load_skill_errors", "resolve_version", "get_skill", "load_catalog",
           "load_references", "get_skill_prompt", "estimate_tokens", "load_reviewers",
           "resolve_version_key"]
