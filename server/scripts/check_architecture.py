"""check_architecture.py：AST 级架构断言（TECH 〔T105〕/§1.4 CI 判据；GATE-0 G0-2）。

断言（BUILD_ARCHITECTURE §4 模块边界）：
  1. rules/ 不 import ai/
  2. modules/ 不 import ai/ 之外的 AI 模块（即 modules 禁 import ai）
  3. ai/ 不直接 import modules 的业务实现（只允许经 Tool 接口——I0 阶段 ai/ 只 import infra/contracts 相关）
  4. 业务代码不直连 litellm / langfuse SDK（api/ modules/ rules/ ws/ worker/）
  5. 模型出口只经 `infra/model_call.call_model` 适配层（阶段 3.5 永久白名单）：
     白名单外出现 `chat_completion` / `stream_chat_completion` 直调即红——防止迁移回退
     与「新文件绕过治理上下文（密级/截断/服务约束）」的静默回归。

零第三方依赖（TECH §1.2ter）：只用标准库 ast。
红 = 阻断合并（exit 1）。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN_SDK = {"litellm", "langfuse", "langfuse.client", "langfuse_python"}

# 断言 5：模型出口直调白名单（阶段 3.5）。
# 业务侧统一走 `infra/model_call.call_model`（内部构造 GatewayCallContext 再调网关）。
# 下列为「合理例外」，新增条目必须在 ADR/实施计划里写明理由，否则应改调用点而非扩白名单。
MODEL_CALL_NAMES = {"chat_completion", "stream_chat_completion"}
MODEL_CALL_WHITELIST_FILES = {
    Path("infra/llm_gateway.py"),        # 定义处（网关自身）
    Path("infra/model_call.py"),         # 适配层：阶段 3.5 的唯一业务出口
    Path("ai/copilot.py"),               # 流式：GatewayModel 未实现 request_stream，ADR-054 保留 legacy
    Path("modules/docparse/layout.py"),  # 同步解析：asyncio.run 包裹，ADR-054 保留 legacy
}
MODEL_CALL_WHITELIST_DIRS = {
    Path("ai/runners"),  # runner 自身（GatewayRunner / SingleStep / MultiStep / PydanticAI）
    Path("scripts"),     # 评测脚本（tenant_id=0，不占租户额度）
}

# 边界矩阵：允许 FROM / 禁止 FROM
# - rules/ → ai/ 禁止
# - modules/ → ai/ 禁止（AI 只能经 ai/ 的 Tool 接口反向调 modules）
# - ai/ → modules/ 禁止（ai/ 只经 Tool 接口；I0 无 Tool handler，全部禁止）
VIOLATIONS = [
    ("rules", "ai", "rules/ 依赖 ai/ 会破坏「AI 关闭时规则照常运行」（PRD 原则 12）"),
    ("modules", "ai", "modules/ 禁 import ai/（AI 能力必须经 ai/ + Tool 接口）"),
    ("ai", "modules", "ai/ 禁直接写业务表/调业务实现（只经 Tool Registry，BUILD_ARCHITECTURE §4）"),
]


def _top_packages(node: ast.AST) -> list[str]:
    """import 的顶层包与子路径。"""
    mods: list[str] = []
    if isinstance(node, ast.Import):
        mods += [alias.name for alias in node.names]
    elif isinstance(node, ast.ImportFrom):
        if node.level == 0 and node.module:
            mods.append(node.module)
        elif node.level > 0:  # 相对导入：按当前包解析
            mods.append(f".rel:{node.module or ''}")
    return mods


def _resolve_relative(pkg_dir: Path, module: str) -> str:
    """相对导入转绝对包名（server/ 为包根）。"""
    rel = pkg_dir.relative_to(SERVER_ROOT)
    parts = list(rel.parts)
    if module:
        parts += module.split(".")
    return ".".join(parts) if parts else ""


def _is_model_call_whitelisted(rel: Path) -> bool:
    if rel in MODEL_CALL_WHITELIST_FILES:
        return True
    return any(rel.parts[: len(d.parts)] == d.parts for d in MODEL_CALL_WHITELIST_DIRS)


def check_model_exit(path: Path) -> list[str]:
    """断言 5：白名单外的 `chat_completion` / `stream_chat_completion` 直调即红。

    同时覆盖两种写法：`from infra.llm_gateway import chat_completion`（import 级）
    与 `gw.chat_completion(...)` / `llm_gateway.chat_completion(...)`（调用级）。
    """
    rel = path.relative_to(SERVER_ROOT)
    if _is_model_call_whitelisted(rel):
        return []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []  # 语法错误由 check_file 报，避免重复

    problems: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("llm_gateway"):
            for alias in node.names:
                if alias.name in MODEL_CALL_NAMES:
                    problems.append(
                        f"{rel}:{node.lineno} import {alias.name} —— 业务代码必须经 infra/model_call.call_model"
                        "（阶段 3.5：直调会丢治理上下文）"
                    )
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else (
                func.attr if isinstance(func, ast.Attribute) else ""
            )
            if name in MODEL_CALL_NAMES:
                problems.append(
                    f"{rel}:{node.lineno} 直调 {name}() —— 业务代码必须经 infra/model_call.call_model"
                    "（阶段 3.5：直调会丢治理上下文）"
                )
    return problems


def check_file(path: Path) -> list[str]:
    rel_pkg = path.relative_to(SERVER_ROOT)
    top = rel_pkg.parts[0] if rel_pkg.parts else ""
    problems: list[str] = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        return [f"{rel_pkg}: 语法错误 {exc}"]

    for node in ast.walk(tree):
        for mod in _top_packages(node):
            if mod.startswith(".rel:"):
                mod = _resolve_relative(path.parent, mod.removeprefix(".rel:"))
            root = mod.split(".")[0]
            # 断言 4：业务代码不直连 LLM/观测 SDK
            if root in {m.split(".")[0] for m in FORBIDDEN_SDK}:
                problems.append(f"{rel_pkg}:{node.lineno} 业务代码直连 {mod}（只允许经 ai/ 网关与 obs 上报器）")
                continue
            # 断言 1–3：边界矩阵
            for src_pkg, dst_pkg, reason in VIOLATIONS:
                if top == src_pkg and root == dst_pkg:
                    problems.append(f"{rel_pkg}:{node.lineno} import {mod} —— {reason}")
    return problems


def check_fold_purity(path: Path) -> list[str]:
    """断言 6（ADR-056/M3 验收机检）：`ai/runlog/fold.py` 是纯折叠——禁止 import 网关与业务模块。

    live 提交与 replay 走同一折叠（单一变异咽喉）；折叠一旦 import 网关/业务代码，
    重放就不再与 live 等价（「resume 是 (events, value) 的纯函数」被破坏）。
    """
    rel = path.relative_to(SERVER_ROOT)
    if rel.as_posix() != "ai/runlog/fold.py":
        return []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []
    problems: list[str] = []
    for node in ast.walk(tree):
        module = None
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            module = node.module or ""
        elif isinstance(node, ast.Import):
            for alias in node.names:
                module = alias.name
        if module and (module.startswith("infra.") or module.startswith("modules.")
                       or module in {"infra", "modules"}):
            problems.append(
                f"{rel}:{node.lineno} 纯折叠模块 import {module} —— fold_events 必须保持纯函数"
                "（ADR-056：折叠 import 网关/业务模块 = replay 与 live 漂移）")
    return problems


def main() -> int:
    problems: list[str] = []
    scanned = 0
    for py in SERVER_ROOT.rglob("*.py"):
        rel = py.relative_to(SERVER_ROOT)
        if any(seg in {".venv", "node_modules", "__pycache__", "migrations", "tests"} for seg in py.parts):
            # migrations/ 由 Alembic 管理（引用全部 models），tests/ 允许组合一切
            continue
        if rel.parts[:3] == ("ai", "evals", "redteam") and py.name.startswith("test_"):
            # 红线测试属组合层（同 tests/ 例外）：允许断言 ORM 元数据等被测对象
            scanned += 1
            continue
        scanned += 1
        problems += check_file(py)
        problems += check_model_exit(py)
        problems += check_fold_purity(py)

    if problems:
        print(f"check_architecture: FAIL（{scanned} 文件，{len(problems)} 处违规）")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"check_architecture: PASS（{scanned} 文件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
