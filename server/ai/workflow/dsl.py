"""HM12 PTC/workflow（AI_HARNESS_MIGRATION_DESIGN §5.2，P3 最小可用版）。

与 dsh workflow/ptc-runtime 的同构点与差异：
- 同构：模型产「编排脚本」、人工审核后沙箱执行、每个子调用走同一守卫管线
  （ToolRegistry.call：四源交集 + 幂等 + 审计——带父 run 归因），执行权与治理权
  仍在确定性层（模型提议、代码决定）。
- 差异（v1 简化，诚实口径）：脚本是 **JSON 步骤 DSL**（白名单动词：set/call/foreach/if/return），
  不是任意 JS——Python 侧无 Node VM，自研文本解析器的攻击面远大于「解释白名单 AST」；
  沙箱 = 解释器只遍历白名单 op 的 JSON 树，无 eval/exec、无 import、无 I/O，
  预算硬闸（max_steps / wall_s / 深度 ≤3）。
- 人工审核：draft → approve → run 三段；run 受 ff_workflow_ptc（默认 off）门控。
"""
from __future__ import annotations

ALLOWED_OPS = frozenset({"set", "call", "foreach", "if", "return"})
ALLOWED_COND_OPS = frozenset({"==", "!=", ">", "<", ">=", "<=", "in", "not_in"})
MAX_DEPTH = 3
MAX_STEPS = 50
MAX_SCRIPT_BYTES = 64 * 1024


def validate_script(script: dict) -> list[str]:
    """静态校验（fail-closed）：op 白名单/必填键/深度/步数/字节数。返回问题清单（空 = 合法）。"""
    problems: list[str] = []
    import json as _json

    if not isinstance(script, dict):
        return ["脚本必须是 JSON 对象"]
    if len(_json.dumps(script, ensure_ascii=False).encode()) > MAX_SCRIPT_BYTES:
        problems.append(f"脚本超过 {MAX_SCRIPT_BYTES} 字节上限")
    steps = script.get("steps")
    if not isinstance(steps, list) or not steps:
        problems.append("steps 必须是非空数组")
        return problems
    _validate_steps(steps, depth=1, count=[0], problems=problems)
    return problems


def _validate_steps(steps: list, *, depth: int, count: list[int], problems: list[str]) -> None:
    if depth > MAX_DEPTH:
        problems.append(f"嵌套深度超过 {MAX_DEPTH}（foreach/if 层数）")
        return
    for st in steps:
        count[0] += 1
        if count[0] > MAX_STEPS:
            problems.append(f"步骤总数超过 {MAX_STEPS} 上限")
            return
        if not isinstance(st, dict):
            problems.append("步骤必须是对象")
            continue
        op = st.get("op")
        if op not in ALLOWED_OPS:
            problems.append(f"非法 op: {op!r}（白名单 {sorted(ALLOWED_OPS)}）")
            continue
        if op == "set" and (not isinstance(st.get("name"), str) or "value" not in st):
            problems.append("set 需要 name + value")
        elif op == "call":
            if not isinstance(st.get("tool"), str) or not st["tool"]:
                problems.append("call 需要 tool（登记 id）")
            if "args" not in st or not isinstance(st.get("args"), dict):
                problems.append("call 需要 args 对象")
        elif op == "foreach":
            if not isinstance(st.get("items"), str) or not st["items"].startswith("$"):
                problems.append("foreach.items 必须是 $ref 引用")
            if not isinstance(st.get("as"), str) or not st["as"]:
                problems.append("foreach.as 必须是变量名")
            if not isinstance(st.get("steps"), list):
                problems.append("foreach.steps 必须是数组")
            else:
                _validate_steps(st["steps"], depth=depth + 1, count=count, problems=problems)
        elif op == "if":
            cond = st.get("cond") or {}
            if not isinstance(cond, dict) or cond.get("op") not in ALLOWED_COND_OPS:
                problems.append(f"if.cond.op 必须是 {sorted(ALLOWED_COND_OPS)} 之一")
            for branch in ("then", "else"):
                if branch in st and not isinstance(st[branch], list):
                    problems.append(f"if.{branch} 必须是数组")
                elif isinstance(st.get(branch), list):
                    _validate_steps(st[branch], depth=depth + 1, count=count, problems=problems)
        elif op == "return" and "value" not in st:
            problems.append("return 需要 value")


__all__ = ["ALLOWED_OPS", "ALLOWED_COND_OPS", "MAX_DEPTH", "MAX_STEPS", "MAX_SCRIPT_BYTES",
           "validate_script"]
