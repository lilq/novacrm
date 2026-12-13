"""HM12 PTC 执行器（沙箱解释器）：只遍历白名单 op 的 JSON 树——无 eval/exec/import/IO。

预算硬闸：max_steps（默认 50）、wall_s（默认 60）、嵌套深度 ≤3（dsl.validate 已静态挡，
运行期再断言一遍）。每个 call 子调用经注入的 execute_tool（= ToolRegistry.call 包装）
走全治理链；异常不中断整批（记入 results，与波次部分结算语义一致）。
"""
from __future__ import annotations

import time
from typing import Any, Awaitable, Callable

from .dsl import ALLOWED_COND_OPS, ALLOWED_OPS, MAX_DEPTH, MAX_STEPS

ToolExecutor = Callable[[str, dict], Awaitable[object]]


def _resolve(value: Any, env: dict) -> Any:
    """替换 $ref 引用：字符串以 $ 开头 → env 变量 + 点路径取值；容器递归；其余原样。"""
    if isinstance(value, str) and value.startswith("$"):
        parts = value[1:].split(".")
        node = env.get(parts[0])
        for seg in parts[1:]:
            if isinstance(node, dict):
                node = node.get(seg)
            elif isinstance(node, list):
                try:
                    node = node[int(seg)]
                except (ValueError, IndexError):
                    return None
            else:
                return None
        return node
    if isinstance(value, dict):
        return {k: _resolve(v, env) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v, env) for v in value]
    return value


def _compare(left: Any, op: str, right: Any) -> bool:
    if op == "==":
        return left == right
    if op == "!=":
        return left != right
    try:
        if op == ">":
            return float(left) > float(right)
        if op == "<":
            return float(left) < float(right)
        if op == ">=":
            return float(left) >= float(right)
        if op == "<=":
            return float(left) <= float(right)
    except (TypeError, ValueError):
        return False
    if op == "in":
        return left in (right or [])
    if op == "not_in":
        return left not in (right or [])
    return False  # 未知比较 fail-closed


class _Budget:
    def __init__(self, max_steps: int, wall_s: float) -> None:
        self.steps = 0
        self.max_steps = max_steps
        self.deadline = time.monotonic() + wall_s

    def tick(self) -> str | None:
        self.steps += 1
        if self.steps > self.max_steps:
            return f"步骤数超过 {self.max_steps} 上限（预算硬闸）"
        if time.monotonic() > self.deadline:
            return f"执行超过 wall {self.deadline:.0f}s 预算（预算硬闸）"
        return None


async def run_workflow(script: dict, *, execute_tool: ToolExecutor,
                       max_steps: int = MAX_STEPS, wall_s: float = 60.0) -> dict:
    """执行已审核脚本。返回 {"ok", "value"?, "steps_executed", "trace", "reason"?}。"""
    budget = _Budget(max_steps, wall_s)
    env: dict[str, Any] = {}
    trace: list[dict] = []
    out = await _run_steps(script.get("steps") or [], env, execute_tool, budget, trace, depth=1)
    if isinstance(out, dict) and out.get("__return__"):
        return {"ok": True, "value": out["__return__"],
                "steps_executed": budget.steps, "trace": trace}
    return {"ok": out is not False and not (isinstance(out, dict) and out.get("error")),
            "value": None, "steps_executed": budget.steps, "trace": trace,
            **({"reason": out.get("error")} if isinstance(out, dict) and out.get("error") else {})}


async def _run_steps(steps: list, env: dict, execute_tool: ToolExecutor,
                     budget: _Budget, trace: list[dict], *, depth: int) -> Any:
    if depth > MAX_DEPTH:
        return {"error": f"嵌套深度超过 {MAX_DEPTH}"}
    for st in steps:
        err = budget.tick()
        if err:
            return {"error": err}
        if not isinstance(st, dict):
            return {"error": "步骤必须是对象"}
        op = st.get("op")
        if op not in ALLOWED_OPS:
            return {"error": f"非法 op: {op!r}（沙箱只执行白名单动词）"}
        if op == "set":
            env[str(st["name"])] = _resolve(st.get("value"), env)
            trace.append({"op": "set", "name": st["name"]})
        elif op == "call":
            tool = str(st["tool"])
            args = _resolve(st.get("args") or {}, env)
            try:
                out = await execute_tool(tool, args)
            except Exception as exc:  # noqa: BLE001 —— 子调用失败不中断整批（部分结算语义）
                out = {"ok": False, "error": str(exc)[:200]}
            sink = str(st.get("as") or tool.split(".")[-1])
            env[sink] = out
            trace.append({"op": "call", "tool": tool, "as": sink})
        elif op == "foreach":
            items = _resolve(st.get("items"), env)
            if not isinstance(items, list):
                return {"error": f"foreach.items 解析结果不是数组（{st.get('items')}）"}
            sink = str(st["as"])
            collected = []
            for item in items:
                env[sink] = item
                r = await _run_steps(st.get("steps") or [], env, execute_tool, budget,
                                     trace, depth=depth + 1)
                if isinstance(r, dict) and r.get("error"):
                    return r
                if isinstance(r, dict) and "__return__" in r:
                    return r
                if r is not None:
                    collected.append(r)
            env[sink + "_results"] = collected
            trace.append({"op": "foreach", "as": sink, "count": len(items)})
        elif op == "if":
            cond = st.get("cond") or {}
            if cond.get("op") not in ALLOWED_COND_OPS:
                return {"error": "if.cond.op 非法"}
            left = _resolve(cond.get("left"), env)
            right = _resolve(cond.get("right"), env)
            branch = st.get("then") if _compare(left, str(cond["op"]), right) else st.get("else")
            r = await _run_steps(branch or [], env, execute_tool, budget, trace, depth=depth + 1)
            if isinstance(r, dict) and (r.get("error") or "__return__" in r):
                return r
            trace.append({"op": "if", "taken": "then" if branch is st.get("then") and branch else "else"})
        elif op == "return":
            return {"__return__": _resolve(st.get("value"), env)}
    return None


__all__ = ["run_workflow", "_resolve", "_compare"]
