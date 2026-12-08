"""门禁豁免 CLI（AI_EVAL_DESIGN §5.2〔E7〕）：双人签署 + 失效期 + 红线不可豁免。

用法：
  python scripts/eval_waiver.py issue --waiver-id w-2026-12-08-1 --gate G3 \
      --reason "仅质量回归 2 例，已建缺陷卡" --requested-by "李工" --approved-by "张工" \
      --expires 2026-12-15T00:00:00+00:00
  python scripts/eval_waiver.py list [--all]
  python scripts/eval_waiver.py revoke --waiver-id w-2026-12-08-1 --by "张工"
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


async def _issue(args) -> int:
    from sqlalchemy import select

    from ai.ledger import AiEvalWaiver
    from ai.evals.gates import validate_waiver
    from infra.db import tenant_session
    from infra.snowflake import new_id

    if args.requested_by.strip() == args.approved_by.strip():
        print("FAIL: 豁免必须第二人签署（requested_by == approved_by）")
        return 1
    try:
        expires = datetime.fromisoformat(args.expires)
    except ValueError:
        print("FAIL: --expires 必须是 ISO8601")
        return 1
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    if expires <= datetime.now(UTC):
        print("FAIL: --expires 必须晚于当前时间")
        return 1
    scope = {"redteam": False, "kind": "quality", "note": args.scope_note or ""}
    candidate = {"gate": args.gate, "requested_by": args.requested_by,
                 "approved_by": args.approved_by, "expires_at": expires.isoformat(),
                 "active": True, "scope": scope}
    ok, why = validate_waiver(candidate, gate=args.gate)
    if not ok:
        print(f"FAIL: {why}")
        return 1
    async with tenant_session(0) as session:
        exists = (await session.execute(select(AiEvalWaiver).where(
            AiEvalWaiver.waiver_id == args.waiver_id))).scalars().first()
        if exists:
            print(f"FAIL: waiver_id 已存在：{args.waiver_id}")
            return 1
        session.add(AiEvalWaiver(
            id=new_id(), tenant_id=0, env=args.env, gate=args.gate,
            waiver_id=args.waiver_id, reason=args.reason,
            requested_by=args.requested_by.strip(), approved_by=args.approved_by.strip(),
            issued_at=datetime.now(UTC), expires_at=expires, active=True, scope=scope))
        # EE 审计补偿（AI_EVAL §4.4〔E38/E43〕）：豁免是高敏管理动作，必须留痕
        from infra.audit_chain import audit_write

        await audit_write(session, 0, category="AI_EVAL_CONFIG", action="eval.waiver.issue",
                          actor_id=0, actor_name=args.approved_by.strip(),
                          target_type="waiver", target_id=args.waiver_id,
                          after={"gate": args.gate, "expires_at": expires.isoformat(),
                                 "requested_by": args.requested_by, "scope": scope})
        await session.commit()
    print(f"waiver issued: {args.waiver_id} gate={args.gate} expires={expires.isoformat()}")
    return 0


async def _list(args) -> int:
    from sqlalchemy import select

    from ai.ledger import AiEvalWaiver
    from infra.db import tenant_session

    async with tenant_session(0) as session:
        stmt = select(AiEvalWaiver).order_by(AiEvalWaiver.gmt_create_time.desc())
        if not args.all:
            stmt = stmt.where(AiEvalWaiver.active.is_(True))
        rows = (await session.execute(stmt)).scalars().all()
    for row in rows:
        print(f"{row.waiver_id}\t{row.gate}\t{row.env}\tactive={row.active}\t"
              f"{row.requested_by}->{row.approved_by}\texpires={row.expires_at.isoformat()}")
    print(f"total={len(rows)}")
    return 0


async def _revoke(args) -> int:
    from sqlalchemy import select

    from ai.ledger import AiEvalWaiver
    from infra.db import tenant_session

    async with tenant_session(0) as session:
        row = (await session.execute(select(AiEvalWaiver).where(
            AiEvalWaiver.waiver_id == args.waiver_id))).scalars().first()
        if row is None:
            print(f"FAIL: 未找到 {args.waiver_id}")
            return 1
        row.active = False
        from infra.audit_chain import audit_write

        await audit_write(session, 0, category="AI_EVAL_CONFIG", action="eval.waiver.revoke",
                          actor_id=0, actor_name=args.by,
                          target_type="waiver", target_id=args.waiver_id,
                          after={"revoked_by": args.by})
        await session.commit()
    print(f"waiver revoked: {args.waiver_id} by {args.by}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    issue = sub.add_parser("issue")
    issue.add_argument("--waiver-id", required=True)
    issue.add_argument("--gate", required=True, choices=["G1", "G2", "G3", "G4"])
    issue.add_argument("--reason", required=True)
    issue.add_argument("--requested-by", required=True)
    issue.add_argument("--approved-by", required=True)
    issue.add_argument("--expires", required=True)
    issue.add_argument("--env", default="prod")
    issue.add_argument("--scope-note", default="")
    listing = sub.add_parser("list")
    listing.add_argument("--all", action="store_true")
    revoke = sub.add_parser("revoke")
    revoke.add_argument("--waiver-id", required=True)
    revoke.add_argument("--by", required=True)
    args = ap.parse_args()
    if args.cmd == "issue":
        return asyncio.run(_issue(args))
    if args.cmd == "list":
        return asyncio.run(_list(args))
    return asyncio.run(_revoke(args))


if __name__ == "__main__":
    sys.exit(main())
