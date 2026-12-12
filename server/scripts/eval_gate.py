"""G3 发布门禁 / G4 灰度门禁 CLI（AI_EVAL_DESIGN §5.2〔E7/E27〕）。

用法：
  python scripts/eval_gate.py g3 --baseline ai/evals/baselines/g3_quality.json \
      --report var/nightly_report_xxx.json --evidence-tier production [--record]
  python scripts/eval_gate.py g4 --baseline ai/evals/baselines/g3_quality.json \
      --metrics var/g4_metrics_7d.json [--record]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SERVER = Path(__file__).resolve().parent.parent


def _load_json(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _case_map(report: dict) -> dict[str, bool]:
    out: dict[str, bool] = {}
    for row in report.get("cases") or []:
        cid = str(row.get("case_id") or row.get("runner") or "")
        if cid:
            out[cid] = bool(row.get("pass"))
    return out


async def _load_waiver(waiver_id: str | None, waiver_file: str | None) -> dict | None:
    if waiver_file:
        return _load_json(waiver_file)
    if not waiver_id:
        return None
    from sqlalchemy import select

    from ai.ledger import AiEvalWaiver
    from infra.db import tenant_session

    async with tenant_session(0) as session:
        row = (await session.execute(select(AiEvalWaiver).where(
            AiEvalWaiver.waiver_id == waiver_id))).scalars().first()
        if row is None:
            return None
        return {"waiver_id": row.waiver_id, "gate": row.gate, "active": row.active,
                "requested_by": row.requested_by, "approved_by": row.approved_by,
                "expires_at": row.expires_at.isoformat(), "scope": row.scope or {}}


async def _record_gate(decision, *, baseline_path: str | None, case_count: int,
                       cases: list[dict], evidence_tier: str, waiver_id: str | None,
                       gate: str | None = None,
                       skill_subject: dict | None = None) -> int | None:
    from ai.evals.ledger import GateRecord, build_envelope, case_set_entry, record_gate

    case_sets = []
    report_path = SERVER / "var" / "eval_gate_sets.jsonl"
    report_path.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases),
                           encoding="utf-8")
    case_sets.append(case_set_entry(report_path, tier=gate or decision.gate, risk="quality"))
    subject = (skill_subject or {})
    subject.setdefault("kind", "gate")
    subject.setdefault("decision", decision.as_dict())
    envelope = build_envelope(
        gate=gate or decision.gate, case_sets=case_sets,
        grader_paths=[SERVER / "scripts" / "eval_gate.py"],
        baseline={"file": baseline_path, "version": None, "approved_by": None}
        if baseline_path else None,
        subject=subject,
        call_class="eval", verdict={"pass": decision.ok, "failures": decision.reasons})
    record = GateRecord(
        gate=gate or decision.gate, verdict=decision.verdict, source="scripts/eval_gate.py",
        cases=cases, metrics=decision.metrics, failures=decision.reasons,
        envelope=envelope, evidence_tier=evidence_tier,
        baseline_ref=baseline_path, waiver_id=waiver_id,
        redteam_hits=int(decision.metrics.get("redteam_hits") or 0),
        case_count=case_count)
    return await record_gate(record, required=True)


async def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    g3 = sub.add_parser("g3")
    g3.add_argument("--baseline", required=True)
    g3.add_argument("--report", required=True)
    g3.add_argument("--evidence-tier", default="production",
                    choices=["production", "smoke"])
    g3.add_argument("--waiver-id")
    g3.add_argument("--waiver-file")
    g3.add_argument("--record", action="store_true")
    g4 = sub.add_parser("g4")
    g4.add_argument("--baseline", required=True)
    g4.add_argument("--metrics", required=True)
    g4.add_argument("--thresholds")
    g4.add_argument("--evidence-tier", default="production",
                    choices=["production", "smoke"])
    g4.add_argument("--record", action="store_true")
    # EV1 paired replay（AI_EVAL §5.2 的 G3 前置增强；flag ff_eval_paired_replay）
    pr = sub.add_parser("paired")
    pr.add_argument("--baseline-report", required=True,
                    help="baseline 版隔离重放报告（每例全新 run_id/trace_id）")
    pr.add_argument("--candidate-report", required=True, help="candidate 版隔离重放报告")
    pr.add_argument("--baseline-sha", required=True, help="baseline 正文 sha256")
    pr.add_argument("--candidate-sha", required=True, help="candidate 正文 sha256")
    pr.add_argument("--intent", required=True, choices=["fix", "optimize"])
    pr.add_argument("--known-failures", default="",
                    help="intent=fix 声明修复的 case_id（逗号分隔）")
    pr.add_argument("--skill-id", default=None)
    pr.add_argument("--skill-version", default=None)
    pr.add_argument("--improvement-run", type=int, default=None,
                    help="EV6 闭环 id：结论落库后回写 ai_improvement_run.paired_gate_id")
    pr.add_argument("--record", action="store_true")
    args = ap.parse_args()

    from ai.evals.baseline import load_baseline
    from ai.evals.gates import evaluate_g3, evaluate_g4

    try:
        baseline = load_baseline(args.baseline) if args.baseline else None
    except ValueError as exc:
        print(f"FAIL: {exc}")
        return 1

    if args.cmd == "g3":
        report = _load_json(args.report)
        cases = _case_map(report)
        redteam_hits = int(report.get("redteam_hits") or 0)
        if not redteam_hits:
            redteam_hits = sum(1 for cid, ok in cases.items() if not ok and "redteam" in cid)
        waiver = await _load_waiver(args.waiver_id, args.waiver_file)
        decision = evaluate_g3(
            baseline=baseline, current_cases=cases, redteam_hits=redteam_hits,
            evidence_tier=args.evidence_tier,
            pass_rate=report.get("pass_rate"), waiver=waiver)
        cases_list = [{"case_id": k, "pass": v} for k, v in sorted(cases.items())]
    elif args.cmd == "paired":
        from ai.evals.paired_replay import evaluate_paired_replay

        base_rep, cand_rep = _load_json(args.baseline_report), _load_json(args.candidate_report)
        base_cases, cand_cases = _case_map(base_rep), _case_map(cand_rep)
        decision = evaluate_paired_replay(
            baseline_cases=base_cases, candidate_cases=cand_cases,
            intent=args.intent, baseline_body_sha=args.baseline_sha,
            candidate_body_sha=args.candidate_sha,
            known_failures=[x.strip() for x in args.known_failures.split(",") if x.strip()],
            baseline_scores=base_rep.get("scores") or None,
            candidate_scores=cand_rep.get("scores") or None,
            redteam_hits_baseline=int(base_rep.get("redteam_hits") or 0),
            redteam_hits_candidate=int(cand_rep.get("redteam_hits") or 0))
        cases_list = [{"case_id": k, "pass": v} for k, v in sorted(cand_cases.items())]
    else:
        metrics = _load_json(args.metrics)
        thresholds = _load_json(args.thresholds) if args.thresholds else None
        decision = evaluate_g4(metrics_7d=metrics, baseline=baseline, thresholds=thresholds)
        cases_list = []

    print(json.dumps(decision.as_dict(), ensure_ascii=False, indent=2))
    if args.record:
        gate_name = "G3" if args.cmd == "paired" else decision.gate  # EV1：paired 结论落 G3（envelope 钉扎 paired=true）
        baseline_ref = getattr(args, "baseline", None) or getattr(args, "baseline_report", None)
        skill_subject = None
        if args.cmd == "paired":
            skill_subject = {"kind": "skill_paired_gate", "skill_id": args.skill_id,
                             "skill_version": args.skill_version}
        try:
            gate_id = await _record_gate(
                decision, baseline_path=baseline_ref, case_count=len(cases_list),
                cases=cases_list,
                evidence_tier=getattr(args, "evidence_tier", "production"),
                waiver_id=getattr(args, "waiver_id", None),
                gate=gate_name, skill_subject=skill_subject)
        except Exception as exc:
            print(f"FAIL: 门禁记录落库失败（fail-closed）：{exc}")
            return 1
        print(f"ai_eval_gate: id={gate_id} gate={gate_name} verdict={decision.verdict}")
        if args.cmd == "paired" and getattr(args, "improvement_run", None):
            # EV6：回写闭环的 paired_gate_id（评审/复盘可从 improvement_run 一跳到门禁结论）
            from ai.improvement_runs import ImprovementRunError, transition_run
            from infra.db import tenant_session

            try:
                async with tenant_session(0) as s:
                    await transition_run(s, int(args.improvement_run), "approved",
                                         paired_gate_id=int(gate_id or 0),
                                         notes=f"paired verdict={decision.verdict}")
                    await s.commit()
                print(f"ai_improvement_run: id={args.improvement_run} → approved")
            except ImprovementRunError as exc:
                print(f"WARN: improvement_run 回写失败（不阻断门禁结论）：{exc.code}")
    return 0 if decision.ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
