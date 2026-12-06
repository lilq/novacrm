"""AG-UI 式生成式 UI 协议（V3-P1-3）。

只允许白名单组件与纯数据 props：前端不执行模型生成的代码/HTML，未知组件一律丢弃。
事件语义（WS 传输沿用既有 ai.stream.*）：
  ai.ui.component  {component, props}
  ai.ui.state      {key, value}
  ai.ui.interrupt  {reason, plan_id}
"""
from __future__ import annotations

import json

PROTOCOL_VERSION = "v1"
COMPONENTS = ("suggestion", "plan", "form", "table", "citations", "timeline", "voice")
MAX_PROPS_BYTES = 4000
MAX_ROWS = 50
MAX_COLS = 12
_FORBIDDEN_KEYS = {"html", "__html", "dangerouslySetInnerHTML", "script", "onclick", "onload"}


def _errs(kind: str, props) -> list[str]:
    if kind not in COMPONENTS:
        return [f"未知组件 {kind}（白名单 {COMPONENTS}）"]
    if not isinstance(props, dict):
        return ["props 必须是对象"]
    raw = json.dumps(props, ensure_ascii=False, default=str)
    errs = []
    if len(raw.encode("utf-8")) > MAX_PROPS_BYTES:
        errs.append(f"props 超过 {MAX_PROPS_BYTES} 字节")
    for k in props:
        if str(k).lower() in _FORBIDDEN_KEYS:
            errs.append(f"禁止的 props 键：{k}")
    if kind == "table":
        rows = props.get("rows") or []
        headers = props.get("headers") or []
        if not isinstance(rows, list) or len(rows) > MAX_ROWS:
            errs.append(f"table.rows ≤ {MAX_ROWS} 行")
        if not isinstance(headers, list) or len(headers) > MAX_COLS:
            errs.append(f"table.headers ≤ {MAX_COLS} 列")
    if kind == "form":
        fields = props.get("fields") or []
        if not isinstance(fields, list) or len(fields) > 12:
            errs.append("form.fields ≤ 12 项")
        for f in fields:
            if not isinstance(f, dict) or not str(f.get("name") or "").strip():
                errs.append("form.field.name 必填")
    return errs


def validate_component(spec: dict) -> tuple[bool, list[str]]:
    if not isinstance(spec, dict):
        return False, ["组件必须是对象"]
    errs = _errs(str(spec.get("component") or ""), spec.get("props") or {})
    return (not errs), errs


def build_component(kind: str, props: dict) -> dict:
    spec = {"type": "ui.component", "component": kind, "props": props}
    ok, errs = validate_component(spec)
    if not ok:
        raise ValueError("；".join(errs))
    return spec
