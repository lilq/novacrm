"""工具目录与检索（CC1 渐进披露 / deferred tools）。

设计口径：
- 目录只暴露 L1 元数据（id/一行摘要/effect/deferred），不把完整 args_schema 常驻 prompt；
- `tool.search` 命中后返回 schema，调用方（MultiStepRunner）把它追加到本轮工具集，
  下一轮模型即可调用——工具仍是硬白名单 + 四源判定，检索不放宽任何权限；
- 检索是确定性关键词评分（零模型、零向量依赖），可重放、可测。
"""
from __future__ import annotations

import re
from typing import Iterable

from ai.contracts import EFFECT_ORDER
from ai.tools.spec import ToolSpec

_SPLIT = re.compile(r"[\s,，。；;:：/\\|()（）\[\]{}<>]+")
_SENTENCE = re.compile(r"[。；;.\n]")


def _tokens(query: str) -> list[str]:
    q = (query or "").strip().lower()
    parts = [p for p in _SPLIT.split(q) if p]
    # 中文无空格时补 2-gram，提升「客户 查询」这类短语命中率；数量有界
    grams: list[str] = []
    if any("\u4e00" <= ch <= "\u9fff" for ch in q):
        cjk = "".join(ch for ch in q if "\u4e00" <= ch <= "\u9fff")
        grams = [cjk[i:i + 2] for i in range(max(0, len(cjk) - 1))][:16]
    return list(dict.fromkeys(parts + grams))


def one_line(spec: ToolSpec) -> str:
    """L1 摘要：优先显式 one_line，否则取 description 首句（≤120 字）。"""
    if spec.one_line:
        return spec.one_line[:120]
    text = (spec.description or "").strip()
    m = _SENTENCE.search(text)
    return (text[:m.start()] if m else text)[:120]


def tool_l1(spec: ToolSpec, *, include_schema: bool = False) -> dict:
    out = {
        "tool_id": spec.id,
        "one_line": one_line(spec),
        "effect": spec.effect.value,
        "deferred": bool(spec.deferred),
    }
    if include_schema:
        out["args_schema"] = spec.args_schema or {}
    return out


def _score(spec: ToolSpec, query: str, tokens: list[str]) -> int:
    q = (query or "").strip().lower()
    tid = spec.id.lower()
    hay = " ".join([tid, one_line(spec).lower(), (spec.description or "").lower(),
                    " ".join(x.lower() for x in (spec.search_hints or []))])
    if not q:
        return 0
    score = 0
    if tid == q:
        score += 100
    elif q in tid:
        score += 50
    hit = 0
    for t in tokens:
        if t in tid:
            score += 20
            hit += 1
        elif t in hay:
            score += 8
            hit += 1
    if tokens and hit == len(tokens):
        score += 15
    return score


def search_specs(specs: Iterable[ToolSpec], query: str, *, k: int = 5,
                 allowed_ids: set[str] | None = None,
                 max_effect: str | None = None) -> list[dict]:
    """确定性检索：返回 L1 + args_schema（供调用方激活 deferred 工具）。"""
    q = (query or "").strip()
    if q.lower().startswith("select:"):
        target = q.split(":", 1)[1].strip()
        for spec in specs:
            if spec.id == target:
                if allowed_ids is not None and spec.id not in allowed_ids:
                    return []
                return [tool_l1(spec, include_schema=True)]
        return []
    tokens = _tokens(q)
    ranked: list[tuple[int, str, ToolSpec]] = []
    cap = EFFECT_ORDER.get(max_effect) if max_effect else None
    for spec in specs:
        if allowed_ids is not None and spec.id not in allowed_ids:
            continue
        if cap is not None and EFFECT_ORDER.get(spec.effect.value, 0) > cap:
            continue
        s = _score(spec, q, tokens)
        if s > 0:
            ranked.append((s, spec.id, spec))
    ranked.sort(key=lambda x: (-x[0], x[1]))
    return [tool_l1(spec, include_schema=True) for _s, _id, spec in ranked[:max(1, min(k, 20))]]


def spec_extras(entry: dict) -> dict:
    """从 C-01 YAML 条目提取 CC1/CC5/CC10 可选字段（保持 registry 装载代码精简）。"""
    return {
        "one_line": str(entry.get("one_line") or ""),
        "deferred": bool(entry.get("deferred", False)),
        "search_hints": list(entry.get("search_hints") or []),
        "concurrency_safe": bool(entry.get("concurrency_safe", False)),
        "parallel_safe": bool(entry.get("parallel_safe", False)),
        "ui": dict(entry.get("ui") or {}),
        "kind": str(entry.get("kind") or "read"),
        "risk": str(entry.get("risk") or "low"),
        "data_class": entry.get("data_class"),
        "target": tuple(entry["target"]) if entry.get("target") else None,
        "version_field": str(entry.get("version_field") or ""),
        "result_cap": int(entry.get("result_cap", 8192)),
    }


def list_specs(reg) -> list[dict]:
    """ToolSpec → 管理面字段投影（含 handler 绑定态与 CC1/CC5/CC10 元数据）。"""
    reg.load()
    return [
        {"id": t.id, "description": t.description, "effect": t.effect.value,
         "effect_source": t.effect_source, "required_permission": t.required_permission,
         "trust_class": t.trust_class, "result_provenance": t.result_provenance,
         "timeout_ms": t.timeout_ms, "queue_class": t.queue_class,
         "max_effect_cap": t.max_effect_cap.value if t.max_effect_cap else None,
         "idempotency": t.idempotency, "args_schema": t.args_schema,
         "field_policies": t.field_policies, "concurrency": t.concurrency,
         "protected_fields": t.protected_fields, "handler_bound": t.handler is not None,
         "one_line": t.one_line, "deferred": t.deferred,
         "search_hints": t.search_hints, "concurrency_safe": t.concurrency_safe,
         "parallel_safe": t.parallel_safe, "kind": t.kind, "risk": t.risk,
         "data_class": t.data_class,
         "target": list(t.target) if t.target else None,
         "version_field": t.version_field, "result_cap": t.result_cap,
         "ui": t.ui}
        for t in reg._tools.values()
    ]


def search_registry(reg, query: str, *, k: int = 5,
                    allowed_ids: set[str] | None = None,
                    max_effect: str | None = None) -> list[dict]:
    """Registry 适配：对注册表中的全部 ToolSpec 做检索（供 tool.search handler 使用）。"""
    reg.load()
    return search_specs(reg._tools.values(), query, k=k,
                        allowed_ids=allowed_ids, max_effect=max_effect)


__all__ = ["one_line", "tool_l1", "search_specs", "search_registry", "spec_extras"]
