"""CC17 技能自创建落库：把成功轨迹挖掘出的草案写入 `ai_skill_draft`。

治理口径（与 EV7 草案一致）：
- 只落 `status=draft`，发布仍走「人工审核 → Git PR → G1 lint → EV1 → gray → active」；
- frontmatter 由平台模板生成（技能 id / max_effect / tools_allow / data_classes），
  模型与用户只补正文；`guard_frontmatter` 对「新建」不适用（无基线），审核时再看正文；
- 必须带 ≥3 条 golden 用例，否则拒绝落库（质量门）。
"""
from __future__ import annotations

import hashlib

from ai.evolution.drafts import AiSkillDraft
from ai.skillify.miner import SkillifyError
from infra.snowflake import new_id

GOLDEN_MIN = 3


def render_markdown(mined: dict) -> str:
    """frontmatter + 正文（frontmatter 只由平台模板生成，不接受模型输入）。"""
    fm = mined.get("frontmatter") or {}
    tools = ", ".join(str(x) for x in (fm.get("tools_allow") or []))
    classes = ", ".join(str(x) for x in (fm.get("data_classes") or []))
    head = "\n".join([
        "---",
        f"skill_id: {fm.get('skill_id', '')}",
        f"max_effect: {fm.get('max_effect', 'READ')}",
        f"tools_allow: [{tools}]",
        f"data_classes: [{classes}]",
        f"source_run_id: {fm.get('source_run_id', '')}",
        "---",
    ])
    return f"{head}\n\n{mined.get('body', '')}".strip()


async def persist_mined_draft(session, *, tenant_id: int, user_id: int, realname: str,
                              mined: dict, rationale: str = "",
                              merge_advice: dict | None = None) -> dict:
    """落库并返回 {draft_id, skill_id}；golden 不足/正文为空 → SkillifyError。"""
    body = str(mined.get("body") or "")
    golden = list(mined.get("golden_cases") or [])
    if not body:
        raise SkillifyError("草案正文为空，拒绝落库")
    if len(golden) < GOLDEN_MIN:
        raise SkillifyError(f"草案必须带 ≥{GOLDEN_MIN} 条 golden 用例（当前 {len(golden)}）")
    fm = mined.get("frontmatter") or {}
    skill_id = str(fm.get("skill_id") or mined.get("skill_id") or "")
    if not skill_id:
        raise SkillifyError("草案缺少 skill_id")
    full_md = render_markdown(mined)
    sha = hashlib.sha256(body.strip().encode("utf-8")).hexdigest()
    draft = AiSkillDraft(
        id=new_id(), tenant_id=tenant_id, skill_id=skill_id, base_version="v0",
        base_body_sha=sha, proposed_body_md=full_md,
        rationale=(rationale or f"从成功 run 轨迹沉淀（sha={mined.get('sha', '')}）")[:2000],
        intent="create", source_kind="trace",
        trace_run_id=int(fm["source_run_id"]) if fm.get("source_run_id") else None,
        source_refs=(mined.get("draft") or {}).get("source_refs"),
        evidence_summary={"golden_cases": golden, "merge_advice": merge_advice,
                          "body_sha": mined.get("sha"), "needs_review": True},
        status="draft", proposed_by=f"user:{user_id}",
        actor_type=1, creator_id=user_id, creator_name=realname or f"成员{user_id}",
    )
    session.add(draft)
    await session.flush()
    return {"draft_id": int(draft.id), "skill_id": skill_id, "status": draft.status,
            "golden_cases": len(golden)}


__all__ = ["GOLDEN_MIN", "persist_mined_draft", "render_markdown"]
