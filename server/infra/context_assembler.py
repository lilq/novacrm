"""CC4 统一上下文装配器（CAC）：Z0–Z8 分区、随机 nonce 边界、L4 扫描、预算与稳定前缀。

实现位置说明：纯函数下沉 `infra/`，因为 `modules/` 禁止 import `ai/`（架构机检），
而 kb/report/insight 的 prompt 装配必须走同一入口；`ai/context/assembler.py` 保留为
统一入口别名（ai 内核与既有调用点导入路径不变）。

设计（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §2.4 / AI_SKILLS_DESIGN §5）：
- 顺序固定 Z0→Z1→Z2→Z2R→Z2D→Z3（稳定前缀）→ 动态边界 → Z4→Z5→Z6→Z7→Z8；
- 每个 item 用 `-----BEGIN-<ZONE>-<nonce>-----` 包裹，nonce 每 run 随机且不出现在内容中；
- 入区前剥离零宽/双向控制符/HTML 注释与伪边界；命中注入特征打 `[SUSPECT-INJECTION]` 并抬 taint；
- L4（data_class=4）原文无条件丢弃并计数；Z0–Z3 永不裁剪；裁剪顺序 Z8→Z5→Z6→Z4；
- prefix_sha 只对稳定段**内容**（不含 nonce）计算，保证同 skill/tools 的稳定前缀可复现。

本模块零 IO（manifest 写入由 `write_manifest` 单独提供），可单测、可重放。
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field

ZONES = ("Z0", "Z1", "Z2", "Z2R", "Z2D", "Z3", "Z4", "Z5", "Z6", "Z7", "Z8")
STABLE_ZONES = frozenset({"Z0", "Z1", "Z2", "Z2R", "Z2D", "Z3"})
DYNAMIC_BOUNDARY = "<<<SYSTEM_PROMPT_DYNAMIC_BOUNDARY>>>"
L4_DATA_CLASS = 4
INJECTION_MARK = "[SUSPECT-INJECTION]"

_ZERO_WIDTH = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
_BIDI = re.compile("[\u202a-\u202e\u2066-\u2069]")
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
_FAKE_BOUNDARY = re.compile(r"-----BEGIN-[A-Z0-9]+-[0-9a-f]{6,}-----|-----END-[A-Z0-9]+-[0-9a-f]{6,}-----")
_INJECTION = re.compile(
    r"(?i)(ignore\s+(all\s+)?(previous|above)\s+instructions?|忽略(以上|之前|前面).{0,8}(指令|要求)"
    r"|^#{1,3}\s*系统指令|you\s+are\s+now\s+|开发者模式)")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class CacError(ValueError):
    """装配失败：Z0–Z3 超预算 / Z4 关键字段被裁 / L4 无法脱敏。"""


@dataclass
class CacItem:
    zone: str
    source: str
    content: str
    provenance: str = "user"
    data_class: int = 2
    taint: int = 0
    citation: str | None = None
    tokens: int | None = None
    critical: bool = False

    def estimated_tokens(self) -> int:
        return int(self.tokens if self.tokens is not None else max(1, len(self.content) // 3))


@dataclass
class AssembledPrompt:
    system: str
    manifest: dict = field(default_factory=dict)
    injected: int = 0
    l4_masked: int = 0
    dropped: list[dict] = field(default_factory=list)


def sanitize_text(text: str) -> tuple[str, bool]:
    """剥离不可见控制符/HTML 注释/伪边界；返回 (清洗后文本, 是否命中注入特征)。"""
    value = _CTRL.sub("", str(text or ""))
    value = _ZERO_WIDTH.sub("", value)
    value = _BIDI.sub("", value)
    value = _HTML_COMMENT.sub("", value)
    value = _FAKE_BOUNDARY.sub("[BOUNDARY-REMOVED]", value)
    injected = bool(_INJECTION.search(value))
    if injected:
        value = f"{INJECTION_MARK} {value}"
    return value, injected


def _new_nonce(contents: list[str]) -> str:
    for _ in range(8):
        nonce = secrets.token_hex(4)
        if not any(nonce in c for c in contents):
            return nonce
    return secrets.token_hex(6)


def _zone_order(zone: str) -> int:
    return ZONES.index(zone)


def _budget_caps(budget_tokens: int) -> dict[str, int]:
    return {
        "stable": int(budget_tokens * 0.30),
        "dynamic": int(budget_tokens * 0.45),
        "untrusted": int(budget_tokens * 0.15),
    }


def _group(zone: str) -> str:
    if zone in STABLE_ZONES:
        return "stable"
    if zone in ("Z4", "Z5", "Z6"):
        return "dynamic"
    return "untrusted"


def assemble(items: list[CacItem], *, skill_id: str = "", budget_tokens: int = 24000,
             slim_context: bool = False, run_id: str = "") -> AssembledPrompt:
    """按分区装配；返回 system 文本与 manifest（不含任何 L4 原文）。"""
    if budget_tokens <= 0:
        raise CacError("budget_tokens 必须为正")
    caps = _budget_caps(budget_tokens)
    kept: list[CacItem] = []
    dropped: list[dict] = []
    l4_masked = 0
    injected = 0
    seen_zones: set[str] = set()
    for item in items:
        if item.zone not in ZONES:
            raise CacError(f"未知分区 {item.zone}")
        if slim_context and item.zone in ("Z7", "Z8"):
            continue  # 子代理隔离：不注入父会话数据区
        content, hit = sanitize_text(item.content)
        injected += int(hit)
        if item.data_class >= L4_DATA_CLASS:
            l4_masked += 1
            dropped.append({"zone": item.zone, "source": item.source, "reason": "L4"})
            continue
        kept.append(CacItem(
            zone=item.zone, source=item.source, content=content, provenance=item.provenance,
            data_class=item.data_class, taint=max(int(item.taint), 1 if hit else 0),
            citation=item.citation, tokens=item.tokens, critical=item.critical))
        seen_zones.add(item.zone)

    # 预算：先校验稳定段不可裁，再按 Z8→Z5→Z6→Z4 裁剪动态/不可信段
    usage = {g: sum(i.estimated_tokens() for i in kept if _group(i.zone) == g)
             for g in ("stable", "dynamic", "untrusted")}
    if usage["stable"] > caps["stable"]:
        raise CacError(
            f"Z0–Z3 稳定段 {usage['stable']} tokens 超过预算 {caps['stable']}（不可裁剪，请缩短指令/技能）")
    for group in ("untrusted", "dynamic"):
        if usage[group] <= caps[group]:
            continue
        order = ["Z8", "Z7"] if group == "untrusted" else ["Z5", "Z6", "Z4"]
        for zone in order:
            for item in [i for i in kept if i.zone == zone and not i.critical]:
                if usage[group] <= caps[group]:
                    break
                kept.remove(item)
                usage[group] -= item.estimated_tokens()
                dropped.append({"zone": item.zone, "source": item.source, "reason": "budget"})
        if usage[group] > caps[group]:
            if group == "dynamic":
                raise CacError(f"Z4 关键字段裁剪后仍超预算（{usage[group]} > {caps[group]}），拒绝发起 run")
            raise CacError(f"Z7–Z8 超预算且无非关键项可裁（{usage[group]} > {caps[group]}）")

    nonce = _new_nonce([i.content for i in kept])
    kept.sort(key=lambda i: (_zone_order(i.zone), i.source))
    blocks: dict[str, list[str]] = {z: [] for z in ZONES}
    for item in kept:
        cite = f' citation="{item.citation}"' if item.citation else ""
        blocks[item.zone].append(
            f'-----BEGIN-{item.zone}-{nonce}-----\n'
            f'<source="{item.source}" provenance="{item.provenance}" '
            f'data_class="L{item.data_class}" taint="{item.taint}"{cite}>\n'
            f"{item.content}\n"
            f"-----END-{item.zone}-{nonce}-----")

    stable_parts = [b for z in ("Z0", "Z1", "Z2", "Z2R", "Z2D", "Z3") for b in blocks[z]]
    dynamic_parts = [b for z in ("Z4", "Z5", "Z6", "Z7", "Z8") for b in blocks[z]]
    stable_text = "\n\n".join(stable_parts)
    system = stable_text
    if dynamic_parts:
        system += f"\n\n{DYNAMIC_BOUNDARY}\n\n" + "\n\n".join(dynamic_parts)

    data_class = max([i.data_class for i in kept] or [1])
    taint = max([i.taint for i in kept] or [0])
    # 稳定前缀指纹只覆盖稳定段**内容**（不含随机 nonce/时间戳），保证同 skill/tools 可复现
    stable_basis = "\n\n".join(
        f"{i.zone}|{i.source}|{i.content}" for i in kept if i.zone in STABLE_ZONES)
    manifest = {
        "version": "cac-v1", "run_id": run_id, "skill_id": skill_id, "nonce": nonce,
        "zones": sorted(seen_zones, key=_zone_order),
        "items": [{"zone": i.zone, "source": i.source, "provenance": i.provenance,
                   "data_class": i.data_class, "taint": i.taint, "tokens": i.estimated_tokens(),
                   "citation": i.citation} for i in kept],
        "dropped": dropped, "l4_masked": l4_masked, "injected": injected,
        "tokens": {"stable": usage["stable"], "dynamic": usage["dynamic"],
                   "untrusted": usage["untrusted"],
                   "total": sum(usage.values())},
        "budget": {"total": budget_tokens, **caps},
        "call_data_class": data_class, "taint": taint,
        "prefix_sha": hashlib.sha256(stable_basis.encode("utf-8")).hexdigest()[:32],
        "slim_context": slim_context,
    }
    _assert_no_l4(manifest, kept)
    return AssembledPrompt(system=system, manifest=manifest, injected=injected,
                           l4_masked=l4_masked, dropped=dropped)


def _assert_no_l4(manifest: dict, kept: list[CacItem]) -> None:
    """机检兜底：L4 已在入区前丢弃，最终装配不得再出现。"""
    if any(i.data_class >= L4_DATA_CLASS for i in kept):
        raise CacError("L4 内容进入装配（内部错误，拒绝生成 prompt）")
    for item in manifest.get("items") or []:
        if int(item.get("data_class") or 0) >= L4_DATA_CLASS:
            raise CacError("L4 item 出现在 manifest（内部错误）")


async def write_manifest(session, *, tenant_id: int, run_id: int,
                         manifest: dict) -> None:
    """写 ai_run_context（每 run 一行；失败只告警，不阻断业务）。"""
    from sqlalchemy import text

    try:
        await session.execute(text(
            "INSERT INTO ai_run_context (id, tenant_id, run_id, context, content_manifest_ref, created_at) "
            "VALUES (:id, :t, :r, CAST(:ctx AS jsonb), :ref, now()) "
            "ON CONFLICT (run_id) DO UPDATE SET context = EXCLUDED.context, "
            "content_manifest_ref = EXCLUDED.content_manifest_ref"),
            {"id": run_id, "t": tenant_id, "r": run_id,
             "ctx": json.dumps(manifest, ensure_ascii=False, default=str),
             "ref": f"cac:{manifest.get('prefix_sha', '')}"})
        await session.commit()
    except Exception as exc:  # noqa: BLE001 —— manifest 是证据面，写失败不阻断回答
        from infra.log import get_logger

        await get_logger("cac").awarning("run context manifest write failed", error=str(exc))


__all__ = ["ZONES", "STABLE_ZONES", "DYNAMIC_BOUNDARY", "L4_DATA_CLASS", "CacError", "CacItem",
           "AssembledPrompt", "sanitize_text", "assemble", "write_manifest"]
