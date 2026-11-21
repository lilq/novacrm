"""check_architecture.py：AST 级架构断言（TECH 〔T105〕/§1.4 CI 判据；GATE-0 G0-2）。

断言（BUILD_ARCHITECTURE §4 模块边界）：
  1. rules/ 不 import ai/
  2. modules/ 不 import ai/ 之外的 AI 模块（即 modules 禁 import ai）
  3. ai/ 不直接 import modules 的业务实现（只允许经 Tool 接口——I0 阶段 ai/ 只 import infra/contracts 相关）
  4. 业务代码不直连 litellm / langfuse SDK（api/ modules/ rules/ ws/ worker/）

零第三方依赖（TECH §1.2ter）：只用标准库 ast。
红 = 阻断合并（exit 1）。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN_SDK = {"litellm", "langfuse", "langfuse.client", "langfuse_python"}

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

    if problems:
        print(f"check_architecture: FAIL（{scanned} 文件，{len(problems)} 处违规）")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"check_architecture: PASS（{scanned} 文件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
