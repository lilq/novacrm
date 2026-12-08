"""judge 运行 / 校准 / 漂移复检 CLI（AI_EVAL_DESIGN §7.5〔E13/E32/E42〕）。

用法：
  python scripts/eval_judge.py rubrics
  python scripts/eval_judge.py judge --rubric quality.general --input in.txt --output out.txt
  python scripts/eval_judge.py calibrate --rubric quality.general --labels labels.jsonl \
      --model qwen-judge --calibrated-by "张工" --out ai/evals/calibrations/quality.general.json
  python scripts/eval_judge.py check --rubric quality.general --artifact <path> [--require-eligible]
  python scripts/eval_judge.py drift --artifact <path> --monthly-kappa 0.52
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SERVER = Path(__file__).resolve().parent.parent


def _load_jsonl(path: str) -> list[dict]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


async def _cmd_judge(args) -> int:
    from ai.evals.judge import judge_case

    input_text = Path(args.input).read_text(encoding="utf-8")
    output_text = Path(args.output).read_text(encoding="utf-8")
    reference = Path(args.reference).read_text(encoding="utf-8") if args.reference else None
    result = await judge_case(args.rubric, input_text=input_text, output_text=output_text,
                              reference=reference)
    print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    return 0


async def _cmd_calibrate(args) -> int:
    from ai.evals.judge import (JudgeError, cohen_kappa, judge_case, load_rubric,
                                write_calibration)

    rubric, sha, _ = load_rubric(args.rubric)
    lo, hi = int(rubric["scale"]["min"]), int(rubric["scale"]["max"])
    rows = _load_jsonl(args.labels)
    human, judge = [], []
    for row in rows:
        human_score = row.get("human_score")
        if human_score is None:
            print("FAIL: labels 缺 human_score")
            return 1
        judge_score = row.get("judge_score")
        if judge_score is None:
            result = await judge_case(args.rubric, input_text=str(row.get("input") or ""),
                                      output_text=str(row.get("output") or ""),
                                      reference=row.get("reference"))
            judge_score = round(result.normalized * (hi - lo) + lo)
        human.append(int(human_score))
        judge.append(int(judge_score))
    try:
        kappa = cohen_kappa(human, judge)
        payload = write_calibration(
            Path(args.out), rubric_sha=sha, model=args.model,
            prompt_version=str(rubric["prompt_version"]), kappa=kappa,
            sample_size=len(rows), calibrated_by=args.calibrated_by)
    except (JudgeError, ValueError) as exc:
        print(f"FAIL: {exc}")
        return 1
    print(f"calibrated: κ={payload['kappa']} sample={payload['sample_size']} "
          f"→ {args.out}")
    return 0 if kappa >= 0.4 else 1


def _cmd_check(args) -> int:
    from ai.evals.judge import JudgeError, calibration_status, load_rubric

    try:
        _rubric, sha, _ = load_rubric(args.rubric)
    except JudgeError as exc:
        print(f"FAIL: {exc}")
        return 1
    artifact = json.loads(Path(args.artifact).read_text(encoding="utf-8")) \
        if Path(args.artifact).exists() else None
    status = calibration_status(artifact, rubric_sha=sha)
    print(json.dumps(status, ensure_ascii=False, indent=2))
    if args.require_eligible and status["status"] != "eligible":
        return 1
    return 0 if status["status"] in ("eligible", "sort_only", "hint_only") else 1


def _cmd_drift(args) -> int:
    from ai.evals.judge import drift_check

    artifact = json.loads(Path(args.artifact).read_text(encoding="utf-8"))
    result = drift_check(artifact, float(args.monthly_kappa))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not result["uncalibrated"] else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("rubrics")
    judge = sub.add_parser("judge")
    judge.add_argument("--rubric", required=True)
    judge.add_argument("--input", required=True)
    judge.add_argument("--output", required=True)
    judge.add_argument("--reference")
    cal = sub.add_parser("calibrate")
    cal.add_argument("--rubric", required=True)
    cal.add_argument("--labels", required=True)
    cal.add_argument("--model", required=True)
    cal.add_argument("--calibrated-by", required=True)
    cal.add_argument("--out", required=True)
    check = sub.add_parser("check")
    check.add_argument("--rubric", required=True)
    check.add_argument("--artifact", required=True)
    check.add_argument("--require-eligible", action="store_true")
    drift = sub.add_parser("drift")
    drift.add_argument("--artifact", required=True)
    drift.add_argument("--monthly-kappa", required=True)
    args = ap.parse_args()

    if args.cmd == "rubrics":
        from ai.evals.judge import RUBRIC_DIR

        for path in sorted(RUBRIC_DIR.glob("*.yaml")):
            print(path.stem)
        return 0
    if args.cmd == "judge":
        return asyncio.run(_cmd_judge(args))
    if args.cmd == "calibrate":
        return asyncio.run(_cmd_calibrate(args))
    if args.cmd == "check":
        return _cmd_check(args)
    return _cmd_drift(args)


if __name__ == "__main__":
    sys.exit(main())
