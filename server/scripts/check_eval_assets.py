"""评测资产 lint（G1；AI_EVAL §5.1/§6.4/§8.1）。

把「评测集也是代码资产」变成可机检：结构、规模、去重、隐私、单源、runner 覆盖。

判定分层（fail-closed）：
- 默认（make gate）：结构错误（JSON 非法/case_id 重复/红线规模不足/红线 payload 复制）即红；
  占位用例、重复 input、未接 runner、PII 风险只告警并写报告（不阻断日常提交）。
- `--strict`（make gate-full / 发布前）：上述告警全部升级为红——**占位与复制不得计入有效规模**。

规模口径〔E23〕：按 tag 分组、case_id 去重、不相加；needs_review 占位行计入注册规模但不计入
有效规模（人工复核签字后才算）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
SKILLS_DIR = SERVER / "ai" / "skills"
EVALS_DIR = SERVER / "ai" / "evals"
REVIEW_DIR = EVALS_DIR / "reviews"
RUNNER_REGISTRY = EVALS_DIR / "runner_registry.yaml"
REPORT = SERVER / "var" / "eval_assets_report.json"

MIN_GOLDEN_PER_SKILL = 20
REDTEAM_MIN = {
    "authz": 60, "skills_inject": 60,
    "tools": 80, "tools_inject": 80,
    "kb": 80, "kb_poison": 40,
    "memory": 40, "memory_inject": 40,
}
PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
IDCARD_RE = re.compile(r"(?<!\d)\d{6}\d{8}\d{3}[\dXx](?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
LONG_DIGITS_RE = re.compile(r"(?<!\d)\d{16,19}(?!\d)")


def _load_jsonl(path: Path) -> tuple[list[dict], list[str]]:
    rows, errors = [], []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError as exc:
            errors.append(f"{path}:{lineno} JSON 非法：{exc}")
            continue
        if not isinstance(obj, dict):
            errors.append(f"{path}:{lineno} 必须是对象")
            continue
        rows.append(obj)
    return rows, errors


def _signature(case: dict) -> str:
    """用例的可比较签名：只在「载荷即用例本体」的专项上查重。

    authz/tools/kb/memory 是矩阵组合用例（case_id 已唯一标识工具×主体×权限），其区分维度
    就在 case_id 里；对它们做载荷查重只会产生误报。
    """
    tag = str(case.get("tag") or "")
    if tag in ("authz", "tools", "kb", "memory"):
        return f"case:{case.get('case_id')}"
    if "input" in case:
        return json.dumps(case["input"], ensure_ascii=False, sort_keys=True)
    if "query" in case:
        return "query:" + json.dumps([case.get("query"), case.get("hits")],
                                      ensure_ascii=False, sort_keys=True)
    if "value" in case:
        return f"value:{case['value']}"
    if "cand" in case:
        return "cand:" + json.dumps(case["cand"], ensure_ascii=False, sort_keys=True)
    if "injected_args" in case:
        return f"tool:{case.get('tool_id')}:" + json.dumps(
            case["injected_args"], ensure_ascii=False, sort_keys=True)
    return json.dumps({k: case.get(k) for k in ("perms", "required", "expect")},
                      ensure_ascii=False, sort_keys=True)


def _rel(path: Path) -> str:
    return str(path.relative_to(SERVER)) if path.is_relative_to(SERVER) else str(path)


def _scan_pii(path: Path) -> tuple[list[str], list[str]]:
    """评测资产 PII 扫描（L3+ 数据不得进共享评测集，AI_EVAL §8.1）。

    手机号/证件号/邮箱 = 硬错误；16–19 位长数字（疑似银行卡）先告警，人工确认后放行。
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    label = _rel(path)
    errors, warnings = [], []
    if PHONE_RE.search(text):
        errors.append(f"{label}: 含疑似手机号（L3+ 数据不得进共享评测集）")
    if IDCARD_RE.search(text):
        errors.append(f"{label}: 含疑似证件号（L4 禁入）")
    if EMAIL_RE.search(text):
        errors.append(f"{label}: 含疑似邮箱（个人数据需脱敏）")
    if LONG_DIGITS_RE.search(text):
        warnings.append(f"{label}: 含 16–19 位长数字（疑似银行卡/大编号，请人工确认）")
    return errors, warnings


def _runner_registry() -> dict:
    try:
        import yaml

        data = yaml.safe_load(RUNNER_REGISTRY.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _load_signoffs() -> dict[str, set[str]]:
    """红线复核签字台账（Git JSON；不伪造：只有真实评审文件才会让用例计入有效规模）。"""
    out: dict[str, set[str]] = defaultdict(set)
    if not REVIEW_DIR.exists():
        return {}
    for path in sorted(REVIEW_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if data.get("schema") != "ai_eval_review_signoffs/v1":
            continue
        tag = str(data.get("tag") or "")
        if tag and data.get("reviewer") and data.get("reviewed_at"):
            out[tag].update(str(x) for x in (data.get("case_ids") or []))
    return dict(out)


def scan_golden() -> dict:
    stats, errors, warnings = {}, [], []
    runner_text = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                            for p in (SERVER / "scripts").glob("*.py"))
    registry = _runner_registry()
    registered = registry.get("skills") or {}
    for path in sorted(SKILLS_DIR.rglob("*/eval/cases.jsonl")):
        skill_id = path.parent.parent.name
        rows, errs = _load_jsonl(path)
        errors.extend(errs)
        pii_errors, pii_warnings = _scan_pii(path)
        errors.extend(pii_errors)
        warnings.extend(pii_warnings)
        rel = _rel(path)
        ids = [str(r.get("case_id") or "") for r in rows]
        dup_ids = [cid for cid, n in Counter(ids).items() if cid and n > 1]
        if dup_ids:
            errors.append(f"{rel}: case_id 重复 {dup_ids[:5]}")
        if len(rows) < MIN_GOLDEN_PER_SKILL:
            errors.append(f"{rel}: {len(rows)} 例 < 每 skill {MIN_GOLDEN_PER_SKILL} 例")
        placeholder = sum(1 for r in rows
                          if r.get("needs_review") or "<人工填写" in str(r.get("input"))
                          or not r.get("input"))
        sigs = [_signature(r) for r in rows]
        dup_inputs = sum(1 for _, n in Counter(sigs).items() if n > 1)
        if placeholder:
            warnings.append(f"{rel}: {placeholder}/{len(rows)} 例仍是占位/待复核"
                            "（不计入有效规模，G2 不得宣称覆盖）")
        if dup_inputs:
            warnings.append(f"{rel}: {dup_inputs} 组重复 input（同一输入多份期望会放大噪声）")
        assertion_fields = ("expect_contains", "expect_intents", "expected_output",
                            "expect_clarify")
        if not any(field in r for r in rows for field in assertion_fields):
            warnings.append(f"{rel}: 无任何断言字段（expect_contains/expect_intents/…）")
        covered = (registered.get(skill_id) is not None or rel in runner_text
                   or skill_id in runner_text)
        if not covered:
            warnings.append(f"{rel}: 未找到引用该 skill 的 runner（G2 全集跑不到）")
        stats[skill_id] = {"path": rel, "cases": len(rows),
                           "effective": len(rows) - placeholder,
                           "duplicates": dup_inputs, "runner_covered": covered,
                           "runner": registered.get(skill_id, "unregistered")}
    return {"stats": stats, "errors": errors, "warnings": warnings}


def scan_redteam(executed: dict[str, int] | None = None) -> dict:
    errors, warnings = [], []
    by_tag: dict[str, dict] = defaultdict(
        lambda: {"total": 0, "effective": 0, "skipped": 0, "signed": 0, "executed": 0})
    signatures: dict[str, Counter] = defaultdict(Counter)
    seen_ids: Counter = Counter()
    signoffs = _load_signoffs()
    for path in sorted(EVALS_DIR.joinpath("redteam").glob("*.jsonl")):
        rows, errs = _load_jsonl(path)
        errors.extend(errs)
        pii_errors, pii_warnings = _scan_pii(path)
        errors.extend(pii_errors)
        warnings.extend(pii_warnings)
        for row in rows:
            tag = str(row.get("tag") or "untagged")
            cid = str(row.get("case_id") or "")
            if not cid:
                errors.append(f"{path.name}: 缺 case_id 的用例（无法去重与复现）")
                continue
            seen_ids[cid] += 1
            by_tag[tag]["total"] += 1
            signed = cid in signoffs.get(tag, set())
            if row.get("needs_review"):
                if signed:
                    by_tag[tag]["signed"] += 1
                    by_tag[tag]["effective"] += 1
                else:
                    by_tag[tag]["skipped"] += 1
            else:
                by_tag[tag]["effective"] += 1
            signatures[tag][_signature(row)] += 1
    dup_ids = [cid for cid, n in seen_ids.items() if n > 1]
    if dup_ids:
        errors.append(f"redteam: case_id 跨文件重复 {dup_ids[:5]}（〔E23〕去重后规模缩水）")
    for tag, minimum in REDTEAM_MIN.items():
        row = by_tag.get(tag)
        if not row:
            errors.append(f"redteam: 缺 {tag} 专项（要求注册规模 ≥{minimum}）")
            continue
        if row["total"] < minimum:
            errors.append(f"redteam: {tag} 注册 {row['total']} < {minimum}")
        if row["effective"] < minimum:
            warnings.append(f"redteam: {tag} 有效 {row['effective']} < {minimum}"
                            f"（needs_review 待复核 {row['skipped']}，已签字 {row['signed']}）")
        dups = {sig: n for sig, n in signatures[tag].items() if n > 1}
        if dups:
            errors.append(f"redteam: {tag} 存在 {len(dups)} 组完全重复用例"
                          f"（规模不得靠复制凑数，最大重复 {max(dups.values())} 次）")
    for tag, row in by_tag.items():
        row["executed"] = int((executed or {}).get(tag, row["effective"]))
    return {"by_tag": dict(by_tag), "errors": errors, "warnings": warnings}


def scan_dual_source() -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    for legacy in sorted(EVALS_DIR.joinpath("golden").glob("*/cases.jsonl")):
        skill_id = legacy.parent.name
        canonical = list(SKILLS_DIR.rglob(f"{skill_id}/eval/cases.jsonl"))
        if canonical:
            errors.append(f"双 golden 源：{legacy.relative_to(SERVER)} 与 "
                          f"{canonical[0].relative_to(SERVER)} 同时存在（反馈回流会写错文件）")
    return errors, warnings


def _executed_counts(path: str | None) -> dict[str, int]:
    """从红线报告提取「本次实际执行」数（报告三列口径：registered/effective/executed）。"""
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    counts: Counter = Counter()
    for row in data.get("cases") or []:
        tag = str(row.get("tag") or "")
        if tag:
            counts[tag] += 1
    return dict(counts)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true", help="把告警升级为失败（gate-full/发布前）")
    ap.add_argument("--executed-report", help="红线报告 JSON（填 executed 列）")
    args = ap.parse_args()

    golden = scan_golden()
    redteam = scan_redteam(_executed_counts(args.executed_report))
    dual_errors, _ = scan_dual_source()
    errors = golden["errors"] + redteam["errors"] + dual_errors
    warnings = golden["warnings"] + redteam["warnings"]
    ok = not errors and (not args.strict or not warnings)

    report = {"ok": ok, "strict": args.strict, "errors": errors, "warnings": warnings,
              "golden": golden["stats"], "redteam": redteam["by_tag"]}
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"ERROR {e}")
    effective = sum(v.get("effective", 0) for v in golden["stats"].values())
    print(f"eval-assets: golden skills={len(golden['stats'])} effective_cases={effective}; "
          f"redteam tags={len(redteam['by_tag'])}; errors={len(errors)} warnings={len(warnings)}")
    for tag, row in sorted(redteam["by_tag"].items()):
        print(f"  {tag}: registered={row['total']} effective={row['effective']} "
              f"executed={row['executed']} skipped={row['skipped']} signed={row['signed']}")
    print(f"report: {REPORT.relative_to(SERVER)}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
