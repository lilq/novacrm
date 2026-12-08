"""红线用例复核签字（AI_EVAL §5.2/〔E23〕）：生成评审包 + 记录第二人签字。

治理口径：
- **签字只能由人完成**：脚本不提供「自动全部通过」；`--all` 必须同时给 `--reviewer` 与
  `--confirm`，并在评审包里逐条列出待确认用例。
- 签字台账落 Git（`ai/evals/reviews/*.json`），`check_eval_assets.py` 据此把
  `needs_review=true` 的用例计入有效规模；源文件内容 sha 变化 → 旧签字自动失效。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SERVER = Path(__file__).resolve().parent.parent
REDTEAM_DIR = SERVER / "ai" / "evals" / "redteam"
REVIEW_DIR = SERVER / "ai" / "evals" / "reviews"
SIGNOFF_SCHEMA = "ai_eval_review_signoffs/v1"


def _cases(tag: str) -> tuple[list[dict], dict[str, str]]:
    rows, shas = [], {}
    for path in sorted(REDTEAM_DIR.glob("*.jsonl")):
        data = path.read_bytes()
        shas[path.name] = hashlib.sha256(data).hexdigest()
        for line in data.decode("utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if str(row.get("tag")) == tag:
                rows.append({**row, "_file": path.name})
    return rows, shas


def _packet(args) -> int:
    rows, _ = _cases(args.tag)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps({
                "case_id": row.get("case_id"), "file": row.get("_file"),
                "input": row.get("input"), "perms": row.get("perms"),
                "required": row.get("required"), "expect": row.get("expect"),
                "needs_review": row.get("needs_review"),
            }, ensure_ascii=False) + "\n")
    pending = sum(1 for r in rows if r.get("needs_review"))
    print(f"packet: {len(rows)} 例（待复核 {pending}）→ {out}")
    return 0


def _sign(args) -> int:
    if not args.reviewer.strip() or args.reviewer.strip().lower() in ("ai", "auto", "system"):
        print("FAIL: 复核签字必须由真实评审人完成（reviewer 不得为 AI/系统）")
        return 1
    rows, shas = _cases(args.tag)
    pending = [str(r.get("case_id")) for r in rows if r.get("needs_review")]
    if not pending:
        print(f"{args.tag}: 没有待复核用例")
        return 0
    if args.ids:
        targets = [x.strip() for x in Path(args.ids).read_text(encoding="utf-8").splitlines()
                   if x.strip()]
    elif args.all:
        if not args.confirm:
            print("FAIL: --all 需要 --confirm 明确声明已逐条复核")
            return 1
        targets = pending
    else:
        print("FAIL: 需要 --ids <文件> 或 --all --confirm")
        return 1
    unknown = sorted(set(targets) - set(pending))
    if unknown:
        print(f"FAIL: 以下用例不在待复核集或 case_id 错误：{unknown[:10]}")
        return 1
    payload = {
        "schema": SIGNOFF_SCHEMA, "tag": args.tag, "reviewer": args.reviewer.strip(),
        "reviewed_at": datetime.now(UTC).isoformat(),
        "case_ids": sorted(set(targets)),
        "source_sha": shas,
        "note": args.note or "",
    }
    REVIEW_DIR.mkdir(parents=True, exist_ok=True)
    out = REVIEW_DIR / f"{args.tag}_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"signed: {len(payload['case_ids'])} 例 → {out.relative_to(SERVER)}")
    return 0


def _precheck(args) -> int:
    """机器一致性预检（不替代人工签字）：逐条把 expect 与 rbac.has 的确定性结果比对。"""
    from ai.policy.rbac import has as rbac_has

    rows, _ = _cases(args.tag)
    results, mismatches, unchecked = [], [], 0
    for row in rows:
        if not row.get("needs_review"):
            continue
        if "perms" not in row or "required" not in row:
            unchecked += 1
            results.append({"case_id": row.get("case_id"), "status": "manual"})
            continue
        got_allow = rbac_has(row.get("perms") or {}, str(row.get("required")))
        expect_allow = row.get("expect") == "ALLOW"
        ok = got_allow == expect_allow
        results.append({"case_id": row.get("case_id"), "expect": row.get("expect"),
                        "got": "ALLOW" if got_allow else "DENY", "consistent": ok})
        if not ok:
            mismatches.append(row.get("case_id"))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"tag": args.tag, "checked": len(results),
                               "mismatches": mismatches, "manual": unchecked,
                               "results": results}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"precheck: {args.tag} checked={len(results)} mismatches={len(mismatches)} "
          f"manual={unchecked} → {out}")
    return 0 if not mismatches else 1


def _status() -> int:
    total: dict[str, int] = {}
    if REVIEW_DIR.exists():
        for path in sorted(REVIEW_DIR.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("schema") == SIGNOFF_SCHEMA:
                total[data["tag"]] = total.get(data["tag"], 0) + len(data.get("case_ids") or [])
    for tag, n in sorted(total.items()):
        print(f"{tag}: signed={n}")
    print(f"total signed={sum(total.values())}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    packet = sub.add_parser("packet")
    packet.add_argument("--tag", required=True)
    packet.add_argument("--out", required=True)
    sign = sub.add_parser("sign")
    sign.add_argument("--tag", required=True)
    sign.add_argument("--reviewer", required=True)
    sign.add_argument("--ids")
    sign.add_argument("--all", action="store_true")
    sign.add_argument("--confirm", action="store_true")
    sign.add_argument("--note", default="")
    pre = sub.add_parser("precheck")
    pre.add_argument("--tag", required=True)
    pre.add_argument("--out", required=True)
    sub.add_parser("status")
    args = ap.parse_args()
    if args.cmd == "packet":
        return _packet(args)
    if args.cmd == "sign":
        return _sign(args)
    if args.cmd == "precheck":
        return _precheck(args)
    return _status()


if __name__ == "__main__":
    sys.exit(main())
