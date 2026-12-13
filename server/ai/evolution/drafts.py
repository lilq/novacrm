"""EV7 候选草案生成与存储（drafts）：证据聚类 → 溯源强制 → frontmatter 禁改 → 落草案。

闭环对齐 harness（`skillclaw_evolve.py`）：
- staging 不可变：base_body_sha 锚定草案基于的正式版本，生成时校验未漂移；
- guidance 必须关联原始会话（`:164-174`）：source_refs 为空或引用的 run/gate 无法核实
  → 草案直接 rejected（fail-closed，防「模型凭空发明改进」）；
- 正式 Skill 哈希不可变（`:252-273`）：frontmatter 治理字段禁止出现在 diff 中——
  改治理（max_effect/tools_allow/autonomy 等）必须走人工 PR。

flag `ff_skill_evolution`：off=不跑；shadow=只产草案与 improvement_run 记录（不通知）；
on=草案进人工审批队列。worker 永不写 Git、不改 ai_skill 状态。
"""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..improvement_runs import create_run as create_improvement_run
from ..ledger import AiEvalGate, AiRunEvent
from infra.db import AuditMixin, Base, TenantMixin
from sqlalchemy import BigInteger, DateTime, Index, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column


class AiSkillDraft(Base, TenantMixin, AuditMixin):
    """EV7 演化候选草案（半自动闭环：机器产草案、人批准、机器执行发布）。

    worker 永不写 Git、不改 `ai_skill` 状态（批准后由人导出标准 PR 进 Git → CI G1 lint →
    sync_registry 入 candidate → EV1 paired replay → 人工走 set_skill_status 发布链）。
    frontmatter 治理字段禁止出现在 diff 中——改治理必须走人工 PR，防模型自我扩权
    （对齐 harness「staging 正式 Skill 哈希不可变」，校验见 guard_frontmatter）。
    （模型定义在本模块而非 ledger.py：域实体与生命周期同处，账本表不再膨胀——W3.4 棘轮口径）
    """

    __tablename__ = "ai_skill_draft"
    __table_args__ = (
        Index("ix_ai_skill_draft_skill", "tenant_id", "skill_id", "gmt_create_time"),
        Index("ix_ai_skill_draft_status", "status", "gmt_create_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    skill_id: Mapped[str] = mapped_column(String(128), nullable=False)
    base_version: Mapped[str] = mapped_column(String(32), nullable=False)
    base_body_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    proposed_body_md: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)      # 改动理由（LLM 产出，供人复核）
    intent: Mapped[str] = mapped_column(String(16), nullable=False)   # fix / optimize / create（CC17）
    # CC17：草案来源（trace=成功轨迹沉淀的新技能；failure=失败证据驱动的修订）
    source_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="failure",
                                             server_default="failure")
    trace_run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source_refs: Mapped[dict | None] = mapped_column(JSON, nullable=True)   # {eval_gate_ids, run_ids}——溯源强制
    evidence_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 失败证据聚类摘要
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    proposed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)  # worker 标识
    reviewed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    review_note: Mapped[str | None] = mapped_column(String(400), nullable=True)
    improvement_run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # → EV6 闭环

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
INTENTS = ("fix", "optimize", "create")
SOURCE_KINDS = ("failure", "trace")
DRAFT_STATUSES = ("draft", "submitted", "approved", "rejected", "superseded")
EVIDENCE_WINDOW_DAYS = 14
MAX_RUN_REFS = 20


# ── 溯源强制（fail-closed；对齐「guidance 必须关联原始会话」） ─────────────

async def verify_sources(session: AsyncSession, source_refs: dict | None) -> tuple[bool, str]:
    """source_refs 里的 run_ids / eval_gate_ids 必须能在 `ai_run_events` / `ai_eval_gate` 核实。"""
    refs = source_refs or {}
    run_ids = [int(x) for x in (refs.get("run_ids") or []) if str(x).strip().lstrip("-").isdigit()]
    gate_ids = [int(x) for x in (refs.get("eval_gate_ids") or []) if str(x).strip().lstrip("-").isdigit()]
    if not run_ids and not gate_ids:
        return False, "source_refs 为空：草案必须关联真实的失败证据（run/gate）"
    if run_ids:
        found = set((await session.execute(select(AiRunEvent.id).where(
            AiRunEvent.id.in_(run_ids[:MAX_RUN_REFS])))).scalars().all())
        missing = [r for r in run_ids[:MAX_RUN_REFS] if int(r) not in found]
        if missing:
            return False, f"run_ids 无法在 ai_run_events 核实：{missing[:5]}"
    if gate_ids:
        found = set((await session.execute(select(AiEvalGate.id).where(
            AiEvalGate.id.in_(gate_ids[:MAX_RUN_REFS])))).scalars().all())
        missing = [g for g in gate_ids[:MAX_RUN_REFS] if int(g) not in found]
        if missing:
            return False, f"eval_gate_ids 无法在 ai_eval_gate 核实：{missing[:5]}"
    return True, "ok"


# ── frontmatter 禁改（对齐「staging 正式 Skill 哈希不可变」） ───────────────

def guard_frontmatter(base_md: str, proposed_md: str) -> None:
    """frontmatter 段必须逐字节一致；缺失/改动即拒绝（治理字段只能走人工 PR）。"""
    base_m = FRONTMATTER_RE.match(base_md or "")
    prop_m = FRONTMATTER_RE.match(proposed_md or "")
    if not base_m or not prop_m:
        raise ValueError("SKILL 正文缺少 frontmatter（--- 头），无法锁定治理字段")
    if base_m.group(1) != prop_m.group(1):
        changed = [ln for ln in prop_m.group(1).splitlines()
                   if ln not in base_m.group(1).splitlines()][:5]
        raise ValueError(f"frontmatter 治理字段禁止由演化改动（须走人工 PR）：{changed}")


# ── 失败证据聚类 ──────────────────────────────────────────────────────────

async def cluster_evidence(session: AsyncSession, *, skill_id: str,
                           window_days: int = EVIDENCE_WINDOW_DAYS,
                           tenant_id: int = 0) -> dict:
    """窗口内失败证据聚类：eval 失败门禁 + 打回/中止 runs；输出可喂 LLM 的摘要与溯源 refs。

    只读哈希/摘要/ID——证据正文留在原表（原则 3：不复制）。
    """
    since = datetime.now(UTC) - timedelta(days=window_days)
    gates = (await session.execute(text(
        "SELECT id, verdict, failures, metrics FROM ai_eval_gate "
        "WHERE gmt_create_time >= :s AND verdict = 'fail' "
        "AND (envelope->'subject'->>'skill_id') = :k "
        "OR (source LIKE :pat AND gmt_create_time >= :s AND verdict = 'fail') LIMIT 20"),
        {"s": since, "k": skill_id, "pat": f"%{skill_id}%"})).mappings().all()
    runs = (await session.execute(text(
        "SELECT id, agent_id, status, error FROM agent_runs "
        "WHERE skill = :k AND status IN (2, 3, 5) AND gmt_create_time >= :s LIMIT 20"),
        {"k": skill_id, "s": since})).mappings().all()
    summary = {
        "window_days": window_days,
        "failed_gates": [{"id": int(g["id"]),
                          "reasons": [str(x)[:120] for x in ((g["failures"] or {}).get("reasons") or [])[:3]]}
                         for g in gates],
        "failed_runs": [{"id": int(r["id"]), "status": int(r["status"]),
                         "error": str(r["error"] or "")[:160]} for r in runs],
    }
    refs = {"eval_gate_ids": [int(g["id"]) for g in gates][:MAX_RUN_REFS],
            "run_ids": [int(r["id"]) for r in runs][:MAX_RUN_REFS]}
    return {"summary": summary, "source_refs": refs}


# ── 草案生成（模型提议；LLM 经注入的 call，便于离线单测） ──────────────────

_SYSTEM_PROMPT = (
    "你是 NovaCRM 的 Skill 修订草案生成器。输入：当前 SKILL.md 正文 + 失败证据摘要。"
    "产出 JSON：{\"proposed_md\": \"完整修订后的 SKILL.md 正文\", \"rationale\": \"改动理由（逐条对应证据）\","
    " \"intent\": \"fix|optimize\"}。硬规则："
    "1) frontmatter（--- 之间）必须与原文逐字一致，禁止改动任何治理字段；"
    "2) 只允许修改正文步骤与 # acceptance 验收条目；"
    "3) 每处修改必须能在证据摘要中找到依据；证据不足以支撑修改时不要改。")


async def generate_draft(session: AsyncSession, *, tenant_id: int, skill_id: str,
                         call_model=None, trigger: str = "eval_fail") -> dict:
    """产候选草案并落库（含 improvement_run 联动）。返回 {"ok", "draft_id", "reason"}。"""
    from ..skill_loader import get_skill

    base_spec = get_skill(skill_id)  # 当前最高版本（active 语义由 loader 保证）
    if base_spec is None:
        return {"ok": False, "reason": f"skill {skill_id} 未注册"}
    base_sha = base_spec.body_hash if hasattr(base_spec, "body_hash") else None
    base_md = base_spec.body

    evidence = await cluster_evidence(session, skill_id=skill_id, tenant_id=tenant_id)
    ok, why = await verify_sources(session, evidence["source_refs"])
    if not ok:
        return {"ok": False, "reason": f"溯源校验失败（fail-closed）：{why}"}

    call = call_model
    if call is None:
        from infra.model_call import call_model as _call_model

        call = _call_model
    result = await call(tenant_id=tenant_id, route_key="*.evaluate", agent_id="a8_coach",
                        system=_SYSTEM_PROMPT,
                        user_content=json.dumps({
                            "skill_md": base_md,
                            "evidence": evidence["summary"],
                            "base_sha": base_sha,
                        }, ensure_ascii=False), temperature=0.0, max_tokens=2000,
                        response_json=True, skill_version=base_spec.version)
    from infra.llm_json import parse_json_object

    data = parse_json_object(getattr(result, "content", "") or "") or {}
    proposed = str(data.get("proposed_md") or "")
    rationale = str(data.get("rationale") or "")
    intent = str(data.get("intent") or "optimize")
    if not proposed or intent not in INTENTS:
        return {"ok": False, "reason": "模型输出不可用（缺 proposed_md 或 intent 非法）"}
    try:
        guard_frontmatter(base_md, proposed)
    except ValueError as exc:
        return {"ok": False, "reason": f"frontmatter 禁改校验失败：{exc}"}

    import hashlib

    from infra.snowflake import new_id

    draft = AiSkillDraft(
        id=new_id(), tenant_id=tenant_id, skill_id=skill_id,
        base_version=base_spec.version,
        base_body_sha=base_sha or hashlib.sha256(base_md.strip().encode()).hexdigest(),
        proposed_body_md=proposed, rationale=rationale, intent=intent,
        source_refs=evidence["source_refs"], evidence_summary=evidence["summary"],
        status="draft", proposed_by=f"evolution-worker@{base_spec.version}",
        actor_type=2, gmt_create_time=datetime.now(UTC))
    session.add(draft)
    await session.flush()
    run = await create_improvement_run(
        session, kind="skill_evolution", trigger=trigger, tenant_id=tenant_id,
        skill_id=skill_id, baseline_skill_version=base_spec.version,
        baseline_body_sha=draft.base_body_sha,
        source_refs=evidence["source_refs"], draft_id=int(draft.id),
        proposed_by="evolution-worker",
        notes=f"intent={intent}；证据 {len(evidence['source_refs'].get('run_ids', []))} runs/"
              f"{len(evidence['source_refs'].get('eval_gate_ids', []))} gates")
    draft.improvement_run_id = int(run.id)
    await session.flush()
    return {"ok": True, "draft_id": int(draft.id), "improvement_run_id": int(run.id),
            "intent": intent}


async def review_draft(session: AsyncSession, *, draft_id: int, decision: str,
                       reviewed_by: str, note: str | None = None,
                       run_status_transition=None) -> dict:
    """人工审批（approve/reject）。worker 之外的审批动作只改 draft 与闭环状态。

    批准后由人把草案导出为 PR 进 Git（export_pr_payload），后续链路（CI lint →
    sync_registry → paired replay → set_skill_status）全部复用既有发布通道。
    """
    if decision not in ("approve", "reject"):
        raise ValueError("decision 必须是 approve/reject")
    draft = (await session.execute(select(AiSkillDraft).where(
        AiSkillDraft.id == draft_id))).scalar_one_or_none()
    if draft is None:
        raise ValueError(f"draft {draft_id} 不存在")
    if draft.status not in ("draft", "submitted"):
        raise ValueError(f"draft 状态 {draft.status} 不可审批")
    draft.status = "approved" if decision == "approve" else "rejected"
    draft.reviewed_by = reviewed_by
    draft.review_note = (note or "")[:400] or None
    if draft.improvement_run_id and run_status_transition is not None:
        await run_status_transition(session, int(draft.improvement_run_id),
                                    "approved" if decision == "approve" else "rejected",
                                    approved_by=reviewed_by, notes=note)
    await session.flush()
    return {"id": int(draft.id), "status": draft.status}


def export_pr_payload(draft: AiSkillDraft) -> dict:
    """批准后导出 PR 工件：文件路径按 skill_loader 目录约定（ai/skills/<domain>/<skill_id>/SKILL.md）。"""
    import hashlib

    proposed_sha = hashlib.sha256(str(draft.proposed_body_md).strip().encode()).hexdigest()
    domain = (draft.skill_id or "").split(".")[0]
    return {"branch": f"evolution/{draft.skill_id}-{draft.id}",
            "files": [{"path": f"ai/skills/{domain}/{draft.skill_id}/SKILL.md",
                       "content": draft.proposed_body_md}],
            "commit_message": f"evolution: {draft.skill_id} {draft.intent}（草案 {draft.id}）",
            "review_evidence": {"rationale": draft.rationale, "source_refs": draft.source_refs,
                                "base_version": draft.base_version,
                                "base_body_sha": draft.base_body_sha,
                                "proposed_body_sha": proposed_sha,
                                "improvement_run_id": draft.improvement_run_id,
                                "approved_by": draft.reviewed_by}}


__all__ = ["DRAFT_STATUSES", "INTENTS", "cluster_evidence", "export_pr_payload",
           "generate_draft", "guard_frontmatter", "review_draft", "verify_sources"]
