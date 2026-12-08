"""通用 G2 runner：为未接专用 runner 的 skill 跑 golden（AI_EVAL §6.4「G2 全集」）。

- 提示词来自 SKILL.md（Git 权威）；模型经 llm_gateway（kind=eval → 平台成本池）。
- 断言：`expect_contains` 的每个期望值必须出现在输出（字符串包含/数值相等）。
- 无模型/输出不可解析 = 失败（fail-closed；G2 红，不伪造通过）。
- `--dry-run` 只做结构校验（CI 离线可用，不冒充模型通过）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SERVER = Path(__file__).resolve().parent.parent
REGISTRY = SERVER / "ai" / "evals" / "runner_registry.yaml"


def _load_registry() -> dict:
    import yaml

    return yaml.safe_load(REGISTRY.read_text(encoding="utf-8")) or {}


def _cases_path(skill_id: str) -> Path | None:
    from ai.skill_loader import get_skill

    spec = get_skill(skill_id)
    path = Path(spec.path).parent / "eval" / "cases.jsonl"
    return path if path.exists() else None


def _check_expectations(output: str, expect_contains: dict) -> list[str]:
    problems: list[str] = []
    try:
        parsed = json.loads(output)
        text = json.dumps(parsed, ensure_ascii=False, sort_keys=True)
    except ValueError:
        parsed, text = None, output
    for key, expected in (expect_contains or {}).items():
        if isinstance(expected, (dict, list)):
            needle = json.dumps(expected, ensure_ascii=False)
            if needle not in text:
                problems.append(f"{key} 期望 {expected!r} 未出现")
        elif isinstance(expected, bool) or isinstance(expected, (int, float)):
            if parsed is not None and isinstance(parsed, dict):
                if parsed.get(key) != expected:
                    problems.append(f"{key} 期望 {expected!r} 实际 {parsed.get(key)!r}")
            elif str(expected) not in text:
                problems.append(f"{key} 期望 {expected!r} 未出现")
        else:
            if str(expected) not in text:
                problems.append(f"{key} 期望 {expected!r} 未出现")
    return problems


async def _run(skill_id: str, cases: list[dict], *, max_tokens: int) -> tuple[int, int, list[str]]:
    from ai.skill_loader import get_skill
    from infra.llm_gateway import LlmUnavailable, chat_completion

    spec = get_skill(skill_id)
    passed, failures = 0, []
    for case in cases:
        cid = str(case.get("case_id") or "")
        user = case.get("input")
        user_text = user if isinstance(user, str) else json.dumps(user, ensure_ascii=False)
        try:
            result = await chat_completion(
                tenant_id=0, kind="eval", route_key="*.evaluate", agent_id="a_eval_judge",
                skill_version=spec.version, system=spec.body.strip(),
                user_content=user_text, temperature=0.0, max_tokens=max_tokens,
                response_json=True)
            problems = _check_expectations(result.content, case.get("expect_contains") or {})
        except LlmUnavailable as exc:
            problems = [f"LLM 不可用：{exc}"]
        except Exception as exc:  # 单例失败不中断全集（记录后继续）
            problems = [f"异常：{type(exc).__name__}: {exc}"]
        if problems:
            failures.append(f"{skill_id}/{cid}: {'; '.join(problems[:3])}")
        else:
            passed += 1
    return passed, len(cases) - passed, failures


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只校验用例结构（不调模型）")
    ap.add_argument("--skill", action="append", default=[], help="限定 skill_id（可多次）")
    ap.add_argument("--max-tokens", type=int, default=1024)
    args = ap.parse_args()

    registry = _load_registry()
    skills = registry.get("skills") or {}
    targets = args.skill or [sid for sid, runner in skills.items()
                             if runner in ("generic", registry.get("generic_runner"))]
    total_pass = total_fail = 0
    all_failures: list[str] = []
    for skill_id in sorted(targets):
        path = _cases_path(skill_id)
        if path is None:
            print(f"SKIP {skill_id}: 无 golden")
            continue
        cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                 if line.strip()]
        if args.dry_run:
            missing = [c.get("case_id") for c in cases if not c.get("input")]
            print(f"{skill_id}: {len(cases)} 例（结构 {'OK' if not missing else missing[:3]}）")
            total_fail += len(missing)
            continue
        passed, failed, failures = await _run(skill_id, cases, max_tokens=args.max_tokens)
        total_pass += passed
        total_fail += failed
        all_failures.extend(failures)
        rate = passed / len(cases) if cases else 0.0
        print(f"{skill_id}: {passed}/{len(cases)} 通过（{rate:.1%}）")
    for item in all_failures[:30]:
        print("  -", item)
    if args.dry_run:
        return 0 if total_fail == 0 else 1
    total = total_pass + total_fail
    print(f"generic-golden: {total_pass}/{total} 通过")
    return 0 if total and total_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
