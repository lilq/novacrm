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
COMPONENTS = ("suggestion", "plan", "form", "table", "citations", "timeline", "voice", "tool")
MAX_PROPS_BYTES = 4000
MAX_ROWS = 50
MAX_COLS = 12
_FORBIDDEN_KEYS = {"html", "__html", "dangerouslySetInnerHTML", "script", "onclick", "onload"}
TOOL_PHASES = ("call", "result", "error", "denied")
TOOL_PREVIEW_KINDS = ("table", "text", "citations", "diff", "none")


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
    if kind == "tool":
        errs.extend(_tool_errs(props))
    return errs


def _tool_errs(props: dict) -> list[str]:
    errs: list[str] = []
    if not str(props.get("tool_id") or "").strip():
        errs.append("tool.tool_id 必填")
    phase = str(props.get("phase") or "")
    if phase not in TOOL_PHASES:
        errs.append(f"tool.phase 只允许 {'/'.join(TOOL_PHASES)}")
    if not str(props.get("title") or "").strip():
        errs.append("tool.title 必填")
    args = props.get("args") or []
    if not isinstance(args, list) or len(args) > 8:
        errs.append("tool.args ≤ 8 项")
    preview = props.get("preview") or {"kind": "none"}
    if not isinstance(preview, dict) or preview.get("kind") not in TOOL_PREVIEW_KINDS:
        errs.append(f"tool.preview.kind 只允许 {'/'.join(TOOL_PREVIEW_KINDS)}")
    if phase in ("error", "denied") and not (props.get("hint") or props.get("error_code")):
        errs.append("tool.error/denied 必须有可读说明（hint 或 error_code）")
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


def _short(value: object, limit: int) -> str:
    return str(value if value is not None else "")[:limit]


def _preview(kind: str, result: dict) -> dict:
    if kind == "citations":
        cites = result.get("citations") or []
        return {"kind": "citations", "items": [{
            "title": _short(c.get("title") or c.get("source"), 60),
            "quote": _short(c.get("quote") or c.get("text"), 120),
        } for c in cites[:5] if isinstance(c, dict)]}
    if kind == "table":
        rows = next((result[k] for k in ("items", "rows", "hits")
                     if isinstance(result.get(k), list)), None)
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            headers = list(rows[0].keys())[:6]
            return {"kind": "table", "headers": [str(h)[:40] for h in headers],
                    "rows": [[_short(r.get(h), 80) for h in headers]
                             for r in rows[:5] if isinstance(r, dict)]}
        return {"kind": "text", "text": _short(json.dumps(result, ensure_ascii=False), 600)}
    if kind == "diff":
        ops = result.get("operations")
        if isinstance(ops, list):
            return {"kind": "diff", "operations": ops[:50]}
        return {"kind": "text", "text": _short(json.dumps(result, ensure_ascii=False), 600)}
    if kind == "none":
        return {"kind": "none"}
    return {"kind": "text", "text": _short(json.dumps(result, ensure_ascii=False), 800)}


def build_tool_component(tool_id: str, phase: str = "call", *, args: dict | None = None,
                         result: object = None, ui: dict | None = None,
                         one_line: str = "", effect: str = "") -> dict:
    """CC10 工具呈现契约：ToolSpec.ui + 调用结果 → 白名单 `tool` 组件（PC/App 同构）。

    - 未知工具也有兜底标题/图标（新增工具只改 yaml 的 ui，不改前端）；
    - 拒绝/失败必须有可读文本（accessibility：不只靠颜色）；
    - props 超限时按「预览 → 参数」顺序裁剪，绝不输出 HTML/脚本键。
    """
    ui = dict(ui or {})
    phase = phase if phase in TOOL_PHASES else "call"
    result_dict = dict(result) if isinstance(result, dict) else {}
    if result_dict.get("denied"):
        phase = "denied"
    elif phase == "result" and result_dict.get("error"):
        phase = "error"
    title = _short(ui.get("title") or one_line or tool_id, 80)
    icon = _short(ui.get("icon") or "tool", 32)
    danger = bool(ui.get("danger")) or effect in ("AUTO_WRITE", "CONFIRM_WRITE")
    keys = ui.get("arg_summary")
    if not isinstance(keys, list) or not keys:
        keys = list((args or {}).keys())[:4]
    arg_items = []
    for key in keys[:8]:
        if key in (args or {}) and args[key] not in (None, ""):
            arg_items.append({"key": str(key)[:40], "value": _short(args[key], 120)})
    kind = str(ui.get("result_preview") or "")
    if kind not in TOOL_PREVIEW_KINDS:
        kind = ("citations" if result_dict.get("citations")
                else "table" if any(isinstance(result_dict.get(k), list)
                                    for k in ("items", "rows", "hits")) else "text")
    preview = _preview(kind, result_dict)
    error_code = _short(result_dict.get("code"), 64) or None
    hint = _short(result_dict.get("hint") or result_dict.get("error"), 200) or None
    props = {
        "tool_id": tool_id, "title": title, "icon": icon, "phase": phase,
        "args": arg_items, "preview": preview, "danger": danger,
        "error_code": error_code, "hint": hint,
    }
    try:
        return build_component("tool", props)
    except ValueError:
        # 超限裁剪：先砍预览，再砍参数；仍失败回最小卡（错误态保底可读）
        props["preview"] = {"kind": "none"}
        props["args"] = arg_items[:2]
        try:
            return build_component("tool", props)
        except ValueError:
            return build_component("tool", {
                "tool_id": tool_id, "title": title[:40], "icon": "tool", "phase": phase,
                "args": [], "preview": {"kind": "none"}, "danger": danger,
                "error_code": error_code, "hint": (hint or "工具调用结果不可展示")[:120],
            })
