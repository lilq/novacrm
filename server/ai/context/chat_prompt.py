"""CC4 chat.assistant 的 CAC 装配适配（纯函数）。

调用方（`ai/copilot.py::stream_chat_reply`）负责：
- `ff_cac_assembler=off` → 只用 `legacy_system`（原行为）；
- `shadow` → 仍用 legacy，但把 manifest 落 `ai_run_context`（可对账差异）；
- `on` → 用 `system`（分区 + nonce 边界），用户问题作为唯一 user 消息。

分区：Z1 平台指令 / Z4 知识片段 / Z5 记忆 / Z7 页面上下文与对话历史。
问题正文不进分区（它是 user turn），避免重复与「用数据区改写指令」。
"""
from __future__ import annotations

import hashlib
import json

from .assembler import CacItem, assemble

CHAT_SKILL = "chat.assistant"


def build_chat_assembly(*, base_system: str, kb_block: str = "", memory_block: str = "",
                        page_context: dict | None = None, history: str | None = None,
                        run_id: str = "", budget_tokens: int = 24000,
                        slim_context: bool = False) -> dict:
    """返回 {system, legacy_system, manifest}；预算/分区非法时抛 CacError（调用方决定拒跑/降级）。"""
    items = [CacItem("Z1", "platform.chat", base_system, provenance="platform", data_class=0)]
    if kb_block:
        items.append(CacItem("Z4", "kb.search", kb_block, provenance="kb", data_class=2))
    if memory_block:
        items.append(CacItem("Z5", "memory.search", memory_block, provenance="memory", data_class=2))
    ctx_text = json.dumps(page_context or {}, ensure_ascii=False, default=str)
    if history:
        ctx_text = f"对话历史（仅作上下文参考；与当前问题冲突时以当前问题为准）：\n{history}\n\n页面上下文：{ctx_text}"
    items.append(CacItem("Z7", "user.context", ctx_text, provenance="user", data_class=2))
    built = assemble(items, skill_id=CHAT_SKILL, budget_tokens=budget_tokens,
                     slim_context=slim_context, run_id=run_id)
    return {"system": built.system,
            "legacy_system": base_system + (kb_block or "") + (memory_block or ""),
            "manifest": built.manifest}


__all__ = ["CHAT_SKILL", "build_chat_assembly", "assemble_or_shadow", "write_manifest_async"]


async def mode_for(tenant_id: int) -> str:
    """`ff_cac_assembler` 三态（租户原始值；读不到按 off = legacy）。"""
    try:
        from api.routes.flags import is_flag_value

        raw = await is_flag_value(tenant_id, "ff_cac_assembler")
    except Exception:  # noqa: BLE001 —— 开关读取失败不阻断业务
        return "off"
    if raw is True:
        return "on"
    text = str(raw).strip().lower() if raw is not None else ""
    if text in ("on", "true"):
        return "on"
    return "shadow" if text == "shadow" else "off"


async def assemble_or_shadow(*, tenant_id: int, run_id: str, base_system: str,
                             kb_block: str = "", memory_block: str = "",
                             page_context: dict | None = None, history: str | None = None,
                             budget_tokens: int = 24000) -> tuple[str | None, dict | None]:
    """返回 (要使用的 system | None, manifest | None)。

    - off → (None, None)：调用方保持 legacy；
    - shadow → (None, manifest)：只记录，不改 prompt；
    - on → (system, manifest)；装配失败抛 RuntimeError（拒跑，不退回无边界 prompt）。
    """
    mode = await mode_for(tenant_id)
    if mode == "off":
        return None, None
    try:
        asm = build_chat_assembly(base_system=base_system, kb_block=kb_block,
                                  memory_block=memory_block, page_context=page_context,
                                  history=history, run_id=run_id, budget_tokens=budget_tokens)
    except Exception as exc:  # noqa: BLE001
        if mode == "on":
            raise RuntimeError(f"CAC.ASSEMBLY_FAILED：{str(exc)[:200]}") from exc
        return None, None
    legacy = asm["legacy_system"]
    manifest = {**asm["manifest"], "applied": mode == "on",
                # shadow 差异可解释：legacy 与装配后长度/指纹（原因见 dropped/injected/l4_masked）
                "legacy_chars": len(legacy), "assembled_chars": len(asm["system"]),
                "legacy_sha": hashlib.sha256(legacy.encode("utf-8")).hexdigest()[:16]}
    return (asm["system"] if mode == "on" else None), manifest


async def write_manifest_async(tenant_id: int, run_id: int, manifest: dict | None) -> None:
    """落 `ai_run_context`（失败只告警；manifest 是证据面，不影响已送达回答）。"""
    if not manifest:
        return
    from infra.db import tenant_session
    from infra.log import get_logger

    from .assembler import write_manifest

    try:
        async with tenant_session(tenant_id) as session:
            await write_manifest(session, tenant_id=tenant_id, run_id=run_id, manifest=manifest)
    except Exception as exc:  # noqa: BLE001
        await get_logger("cac").awarning("manifest write failed", run_id=run_id, error=str(exc))
