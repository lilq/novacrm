"""评测门禁账本（G1–G4 结论落 PG；AI_EVAL_DESIGN §5.3/§9.3/§8.3）。

设计口径：
- **事实源**：门禁结论、基线工件、评测集版本（sha256）在 PostgreSQL/Git；平台 trace 只作证据。
- **可复现钉扎**：每次判定把 case_set_sha、grader_sha、baseline_ref、subject、endpoint、
  runtime（seed/env/clock）写入 `ai_eval_gate.envelope`，并通过可索引列冗余关键值。
- **证据等级**：`evidence_tier=smoke`（开发档 llama.cpp / 离线桩）只允许 G1；
  出现 G2–G4 直接拒绝落库（〔E58〕W1 出口判据的可机检断言）。
- **红线不可豁免**：`redteam_hits > 0` 时不允许带 `waiver_id` 通过（AI_EVAL §5.2〔E7〕）。

本模块不读平台、不调模型，只做「记录 + 校验」；与 runner 解耦，便于单测与离线复算。
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

GATES = ("G1", "G2", "G3", "G4")
VERDICTS = ("pass", "fail", "waived", "insufficient_evidence", "skip")
EVIDENCE_TIERS = ("smoke", "production")
SCHEMA = "ai_eval_envelope/v1"
_CANONICAL = {"ensure_ascii": False, "sort_keys": True, "separators": (",", ":")}


class EvalGateError(ValueError):
    """门禁记录违反治理约束（证据等级/豁免/基线），fail-closed。"""


def canonical_json(value: object) -> str:
    return json.dumps(value, **_CANONICAL)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def case_set_entry(path: Path, *, tier: str = "G1", risk: str = "safety") -> dict:
    """评测集清单项：case_id + 文件内容 sha（Langfuse 无 item 级版本历史，故以文件 sha 钉扎）。

    文件缺失 = 空清单（由调用方决定是否 FAIL；本函数不做静默补 0 以外的推断）。
    """
    path = Path(path)
    if not path.exists():
        return {"path": str(path), "sha256": None, "cases": 0, "tier": tier, "risk": risk}
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {"path": str(path), "sha256": sha256_file(path), "cases": len(lines),
            "tier": tier, "risk": risk}


def case_set_sha(entries: list[dict]) -> str:
    """评测集版本键：按 path 排序后的（path, sha256, cases）规范化哈希。"""
    stable = sorted(({"path": e.get("path"), "sha256": e.get("sha256"),
                      "cases": e.get("cases")} for e in entries), key=lambda e: str(e["path"]))
    return sha256_bytes(canonical_json(stable).encode("utf-8"))


def grader_sha(paths: list[Path]) -> str:
    """评测器版本：grader 源码内容哈希（同一份代码既跑本地 runner，也可供 dispatcher 执行）。"""
    h = hashlib.sha256()
    for p in sorted((Path(x) for x in paths), key=lambda x: str(x)):
        if not p.exists():
            continue
        h.update(str(p.name).encode("utf-8"))
        h.update(p.read_bytes())
    return h.hexdigest()


def build_envelope(*, gate: str, case_sets: list[dict], grader_paths: list[Path],
                   baseline: dict | None = None, subject: dict | None = None,
                   endpoint: dict | None = None, call_class: str | None = None,
                   context: dict | None = None, runtime: dict | None = None,
                   verdict: dict | None = None) -> dict:
    """run_envelope：凡不能重跑复现的结论不得作为发布依据（AI_EVAL §5.3〔E8〕）。"""
    if gate not in GATES:
        raise EvalGateError(f"非法门禁 {gate!r}（权威枚举 {GATES}）")
    env = {
        "schema": SCHEMA,
        "gate": gate,
        "case_set": case_sets,
        "case_set_sha": case_set_sha(case_sets),
        "grader": {"paths": [str(p) for p in grader_paths], "sha": grader_sha(grader_paths)},
        "baseline": baseline or {"file": None, "version": None, "approved_by": None},
        "subject": subject or {},
        "endpoint": endpoint or {},
        "call_class": call_class,
        "context": context or {},
        "runtime": {
            "env": os.environ.get("NOVA_ENV", "dev"),
            "seed": int(os.environ.get("NOVA_EVAL_SEED", "0")),
            "clock_source": "system",
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            **(runtime or {}),
        },
        "verdict": verdict or {},
        "generated_at": datetime.now(UTC).isoformat(),
    }
    return env


def endpoint_descriptor(endpoint_id: str | None = None, model: str | None = None,
                        kind: str | None = None, ctx_window: int | None = None,
                        quant: str | None = None, kv_dtype: str | None = None,
                        serving: str | None = None) -> dict:
    """端点四元组（〔E58〕）：endpoint_ref + weight_revision + quant + kv_dtype 一并钉扎。"""
    return {"endpoint_id": endpoint_id, "model": model, "kind": kind,
            "ctx_window": ctx_window, "quant": quant, "kv_dtype": kv_dtype,
            "serving": serving}


def validate_gate_record(*, gate: str, verdict: str, evidence_tier: str,
                         redteam_hits: int, waiver_id: str | None,
                         baseline_ref: str | None) -> None:
    """落库前的治理校验（fail-closed；宁可拒绝记录，也不产生「看起来通过」的假证据）。"""
    if gate not in GATES:
        raise EvalGateError(f"非法门禁 {gate!r}")
    if verdict not in VERDICTS:
        raise EvalGateError(f"非法结论 {verdict!r}（权威枚举 {VERDICTS}）")
    if evidence_tier not in EVIDENCE_TIERS:
        raise EvalGateError(f"非法证据等级 {evidence_tier!r}（权威枚举 {EVIDENCE_TIERS}）")
    if evidence_tier == "smoke" and gate != "G1":
        raise EvalGateError(
            f"{gate} 不接受开发档/桩证据（evidence_tier=smoke）——"
            "开发档结果只能在 G1 冒烟；升格需在生产四元组下复跑同一评测集（E58）")
    if verdict == "waived" and not waiver_id:
        raise EvalGateError("waived 结论必须携带 waiver_id（第二人签署 + 失效期）")
    if redteam_hits > 0 and verdict in ("pass", "waived"):
        raise EvalGateError("红线命中 > 0 不可通过、不可豁免（AI_EVAL §5.2）")
    if gate in ("G3", "G4") and not baseline_ref:
        raise EvalGateError(f"{gate} 必须引用已批准的 baseline_ref（无基线不能放行）")


@dataclass
class GateRecord:
    gate: str
    verdict: str
    source: str
    cases: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    envelope: dict = field(default_factory=dict)
    evidence_tier: str = "smoke"
    baseline_ref: str | None = None
    waiver_id: str | None = None
    redteam_hits: int = 0
    case_count: int | None = None
    env: str | None = None
    tenant_id: int | None = 0

    def validate(self) -> None:
        validate_gate_record(gate=self.gate, verdict=self.verdict,
                             evidence_tier=self.evidence_tier,
                             redteam_hits=self.redteam_hits,
                             waiver_id=self.waiver_id,
                             baseline_ref=self.baseline_ref)


async def record_gate(record: GateRecord, *, required: bool = False,
                      session=None) -> int | None:
    """写 `ai_eval_gate`（结论永久保留；明细仍以 Git/平台为准）。

    required=True 时数据库不可用即抛错（发布门禁 fail-closed）；False 时返回 None 并留待调用方
    显式告警——离线 G1 可以没有 PG，但「离线跑过」不能据此宣称已留痕。
    """
    record.validate()
    env = record.env or os.environ.get("NOVA_ENV", "dev")
    envelope = record.envelope or {}
    case_set = envelope.get("case_set_sha")
    grader = (envelope.get("grader") or {}).get("sha")

    from ai.ledger import AiEvalGate
    from infra.db import tenant_session, utcnow
    from infra.snowflake import new_id

    async def _write(sess) -> int:
        row = AiEvalGate(
            id=new_id(), tenant_id=record.tenant_id, env=env, gate=record.gate,
            verdict=record.verdict, cases={"items": record.cases},
            metrics=record.metrics, failures={"items": record.failures},
            envelope=envelope, case_count=record.case_count if record.case_count is not None
            else len(record.cases), redteam_hits=record.redteam_hits,
            case_set_sha=case_set, grader_sha=grader, baseline_ref=record.baseline_ref,
            waiver_id=record.waiver_id, evidence_tier=record.evidence_tier,
            source=record.source, gate_version=envelope.get("schema"),
            gmt_create_time=utcnow(),
        )
        sess.add(row)
        await sess.commit()
        return int(row.id)

    try:
        if session is not None:
            return await _write(session)
        async with tenant_session(record.tenant_id) as sess:
            return await _write(sess)
    except Exception:
        if required:
            raise
        return None


async def load_recent_gates(gate: str, limit: int = 20) -> list:
    """读最近门禁结论（发布评审/举证用；只读）。"""
    from ai.ledger import AiEvalGate
    from infra.db import tenant_session

    async with tenant_session(0) as session:
        rows = (await session.execute(
            select(AiEvalGate).where(AiEvalGate.gate == gate)
            .order_by(AiEvalGate.gmt_create_time.desc()).limit(limit))).scalars().all()
        return list(rows)
