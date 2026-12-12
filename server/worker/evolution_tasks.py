"""EV7 半自动 Skill 演化任务（从 worker.main 拆出，W3.4 棘轮口径；batch 队列）。

flag ff_skill_evolution 三态：off=空转；shadow=只产草案与 improvement_run 记录；
on=草案进人工审批队列。草案生成实现在 `ai/evolution/drafts.py`。
"""
from __future__ import annotations

from .broker import batch_broker


async def _skill_evolution_impl(tenant_id: int = 0) -> dict:
    """演化任务实现：按目标清单产候选草案（shadow=只记录；on=进审批队列）。"""
    from ai.evolution.drafts import generate_draft
    from ai.evolution.worker import evolution_mode, target_skills
    from infra.db import tenant_session as _tenant_session
    from infra.log import get_logger
    from modules.identity.service import is_flag_value

    log = get_logger("evolution")
    mode = evolution_mode(await is_flag_value(None, "ff_skill_evolution"))
    if mode == "off":
        return {"ok": True, "skipped": "flag off"}
    results = []
    async with _tenant_session(tenant_id) as session:
        for skill_id in target_skills():
            try:
                r = await generate_draft(session, tenant_id=tenant_id, skill_id=skill_id)
            except Exception as exc:  # noqa: BLE001 —— 单个 skill 失败不拖垮整轮
                await log.awarning("draft generation failed",
                                   skill_id=skill_id, error=str(exc))
                r = {"ok": False, "reason": f"EXC:{type(exc).__name__}"}
            results.append({"skill_id": skill_id, **r})
        await session.commit()
    return {"ok": True, "mode": mode, "results": results}


skill_evolution_weekly = batch_broker.task(_skill_evolution_impl)

__all__ = ["skill_evolution_weekly"]
