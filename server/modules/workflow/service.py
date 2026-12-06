"""租户 AI Action 工作流：DSL 校验、条件匹配、模板渲染（V3-P1-4）。

DSL 只允许「通知 / 建任务 Plan / 建议卡」三类动作，不暴露任意工具调用；
Effect 与权限仍由既有 Plan/Tool Gateway 判定——工作流不是第二个策略执行点。
"""
from __future__ import annotations

import re

OPS = frozenset({"eq", "ne", "in", "contains", "gt", "gte", "lt", "lte", "exists", "startswith"})
ACTION_TYPES = frozenset({"notify", "task.create", "suggestion"})
MAX_CONDITIONS = 10
MAX_ACTIONS = 5
_PATH_RE = re.compile(r"^[A-Za-z0-9_]{1,32}(?:\.[A-Za-z0-9_]{1,32}){0,2}$")
_TPL_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.]{1,80})\s*\}\}")


class WorkflowInvalid(ValueError):
    pass


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise WorkflowInvalid(msg)


def validate_dsl(dsl: dict) -> dict:
    _check(isinstance(dsl, dict), "DSL 必须是 JSON 对象")
    trigger = dsl.get("trigger")
    _check(isinstance(trigger, dict), "缺 trigger")
    _check(bool(str(trigger.get("event") or "").strip()) or bool(str(trigger.get("cron") or "").strip()),
           "trigger 需要 event 或 cron")
    conds = trigger.get("conditions") or []
    _check(isinstance(conds, list) and len(conds) <= MAX_CONDITIONS, f"conditions ≤ {MAX_CONDITIONS} 条")
    for c in conds:
        _check(isinstance(c, dict), "condition 必须是对象")
        _check(bool(_PATH_RE.match(str(c.get("field") or ""))), f"非法 condition.field: {c.get('field')}")
        _check(str(c.get("op") or "") in OPS, f"非法 condition.op: {c.get('op')}")
    actions = dsl.get("actions") or []
    _check(isinstance(actions, list) and 1 <= len(actions) <= MAX_ACTIONS, f"actions 1–{MAX_ACTIONS} 条")
    for a in actions:
        _check(isinstance(a, dict), "action 必须是对象")
        t = str(a.get("type") or "")
        _check(t in ACTION_TYPES, f"非法 action.type: {t}（允许 {sorted(ACTION_TYPES)}）")
        if t == "notify":
            _check(bool(str(a.get("title") or "").strip()), "notify.title 必填")
            _check(len(str(a.get("content") or "")) <= 1000, "notify.content ≤1000 字")
        elif t == "task.create":
            _check(bool(str(a.get("title") or "").strip()), "task.create.title 必填")
            days = a.get("deadline_days")
            _check(days is None or (isinstance(days, int) and 0 <= days <= 365), "deadline_days 0–365")
        elif t == "suggestion":
            _check(bool(str(a.get("conclusion") or "").strip()), "suggestion.conclusion 必填")
    return dsl


def _get_path(payload: dict, path: str):
    cur = payload
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _cmp(actual, op: str, expected) -> bool:
    if op == "exists":
        return actual is not None
    if op == "eq":
        return actual == expected
    if op == "ne":
        return actual != expected
    if op == "in":
        return actual in (expected or [])
    if op == "contains":
        return str(expected or "") in str(actual or "")
    if op == "startswith":
        return str(actual or "").startswith(str(expected or ""))
    try:
        a, b = float(actual), float(expected)
    except (TypeError, ValueError):
        return False
    return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]


def match_conditions(dsl: dict, payload: dict) -> tuple[bool, list[dict]]:
    """返回 (全部条件是否满足, 逐条判定明细)——明细进运行记录，便于排障。"""
    conds = (dsl.get("trigger") or {}).get("conditions") or []
    details = []
    for c in conds:
        actual = _get_path(payload or {}, str(c.get("field")))
        ok = _cmp(actual, str(c.get("op")), c.get("value"))
        details.append({"field": c.get("field"), "op": c.get("op"), "expected": c.get("value"),
                        "actual": actual, "ok": ok})
    return all(d["ok"] for d in details), details


def render_template(text: str, payload: dict, limit: int = 200) -> str:
    def repl(m: re.Match) -> str:
        v = _get_path(payload or {}, m.group(1))
        return "" if v is None else str(v)

    return _TPL_RE.sub(repl, str(text or ""))[:limit]
