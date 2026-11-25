"""CI 脚本：未定义名检查（AST 级，仅标准库）——找出「被读取但既未在任何外层作用域绑定、也非内建」的名字。

为什么需要（ADR-041 B.2）：`worker/`、`scheduler/` 与各服务层的惯例是**函数内局部导入**，漏写导入时
import 与启动都不报错，只有真正执行到那一行才 NameError。I7 记忆批次里抽取任务与每日作业一执行就崩、
撞单升级作业漏 `UTC`，都是这样漏过的；Python 的编译期检查（`python -m py_compile`）只查语法不查名字。

检查口径（保守：只报确定未定义的，不报「可能未定义」）：
- 模块级绑定不按出现顺序：函数体在调用时才解析名字，引用后面定义的辅助函数是合法的
- 函数 / 类 / 推导式各自成作用域；内层函数能看到外层函数的形参与局部绑定；`global` / `nonlocal` 归入对应层
- 延迟注解（`from __future__ import annotations`）不求值，注解里的名字不参与检查
- 装饰器、参数默认值在外层作用域求值；`except … as e` 的名字只在处理体内可见

用法：python scripts/check_undefined_names.py [目录或文件 …]（默认：api ai infra modules rules scheduler worker scripts）
退出码：0 = 通过；1 = 发现未定义名；2 = 文件无法解析。
"""

from __future__ import annotations

import ast
import builtins
import os
import sys

ROOTS = ("api", "ai", "infra", "modules", "rules", "scheduler", "worker", "scripts")
BUILTINS = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__", "__spec__", "__loader__", "__path__"}


def module_bound(tree: ast.AST) -> set[str]:
    """模块级全部绑定名：进入 if/try/with/for 等顶层块与类体，但不进入函数体。"""
    names: set[str] = set()

    class V(ast.NodeVisitor):
        def bind(self, t: ast.expr) -> None:
            if isinstance(t, ast.Name):
                names.add(t.id)
            elif isinstance(t, (ast.Tuple, ast.List)):
                for e in t.elts:
                    self.bind(e)
            elif isinstance(t, ast.Starred):
                self.bind(t.value)

        def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
            names.add(node.name)

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Lambda(self, node: ast.Lambda) -> None:
            pass

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            names.add(node.name)  # 类体里的名字只在类体内可见，不属于模块级：不进入类体


        def visit_Import(self, node: ast.Import) -> None:
            for n in node.names:
                names.add((n.asname or n.name).split(".")[0])

        def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
            for n in node.names:
                names.add(n.asname or n.name)

        def visit_Assign(self, node: ast.Assign) -> None:
            for t in node.targets:
                self.bind(t)
            self.generic_visit(node)

        def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
            self.bind(node.target)
            self.generic_visit(node)

        def visit_For(self, node: ast.For | ast.AsyncFor) -> None:
            self.bind(node.target)
            self.generic_visit(node)

        visit_AsyncFor = visit_For

        def visit_With(self, node: ast.With | ast.AsyncWith) -> None:
            for it in node.items:
                if it.optional_vars is not None:
                    self.bind(it.optional_vars)
            self.generic_visit(node)

        visit_AsyncWith = visit_With

        def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
            if node.name:
                names.add(node.name)
            self.generic_visit(node)

    V().visit(tree)
    return names


class Checker(ast.NodeVisitor):
    def __init__(self, path: str) -> None:
        self.path = path
        self.scopes: list[set[str]] = [set()]  # [0] = 模块级；之后依次是函数 / 类 / 推导式作用域
        self.out: set[tuple[int, str]] = set()

    # ── 绑定 ──
    def bind(self, t: ast.expr) -> None:
        if isinstance(t, ast.Name):
            self.scopes[-1].add(t.id)
        elif isinstance(t, (ast.Tuple, ast.List)):
            for e in t.elts:
                self.bind(e)
        elif isinstance(t, ast.Starred):
            self.bind(t.value)

    def visit_Import(self, node: ast.Import) -> None:
        for n in node.names:
            self.scopes[-1].add((n.asname or n.name).split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for n in node.names:
            self.scopes[-1].add(n.asname or n.name)

    def visit_Assign(self, node: ast.Assign) -> None:
        for t in node.targets:
            self.bind(t)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self.bind(node.target)
        if node.value:
            self.visit(node.value)  # 注解不求值（延迟注解）

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.visit(node.value)
        self.bind(node.target)

    def visit_For(self, node: ast.For | ast.AsyncFor) -> None:
        self.visit(node.iter)
        self.bind(node.target)
        for s in node.body + node.orelse:
            self.visit(s)

    visit_AsyncFor = visit_For

    def visit_With(self, node: ast.With | ast.AsyncWith) -> None:
        for it in node.items:
            self.visit(it.context_expr)
            if it.optional_vars is not None:
                self.bind(it.optional_vars)
        for s in node.body:
            self.visit(s)

    visit_AsyncWith = visit_With

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type:
            self.visit(node.type)
        if node.name:
            self.scopes[-1].add(node.name)
        for s in node.body:
            self.visit(s)

    def visit_Global(self, node: ast.Global) -> None:
        self.scopes[0].update(node.names)

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        for s in self.scopes[:-1]:
            s.update(node.names)

    # ── 新作用域：函数 / 类 / 推导式 ──
    def _function(self, node, name: str | None = None) -> None:
        a = node.args
        for d in a.defaults + [d for d in a.kw_defaults if d is not None] + getattr(node, "decorator_list", []):
            self.visit(d)  # 默认值与装饰器在外层作用域求值
        if name:
            self.scopes[-1].add(name)
        scope = {x.arg for x in a.args + a.posonlyargs + a.kwonlyargs}
        if a.vararg:
            scope.add(a.vararg.arg)
        if a.kwarg:
            scope.add(a.kwarg.arg)
        self.scopes.append(scope)
        body = node.body if isinstance(node.body, list) else [node.body]
        for s in body:
            self.visit(s)
        self.scopes.pop()

    def visit_FunctionDef(self, node) -> None:
        self._function(node, node.name)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node) -> None:
        self._function(node)

    def visit_ClassDef(self, node) -> None:
        for d in node.decorator_list + node.bases + [k.value for k in node.keywords if k.value]:
            self.visit(d)
        self.scopes[-1].add(node.name)
        self.scopes.append(set())
        for s in node.body:
            self.visit(s)
        self.scopes.pop()

    def _comp(self, node) -> None:
        gens = node.generators
        self.visit(gens[0].iter)  # 首个可迭代对象在外层作用域求值
        self.scopes.append(set())
        for i, g in enumerate(gens):
            if i:
                self.visit(g.iter)
            self.bind(g.target)
            for cond in g.ifs:
                self.visit(cond)
        for f in ("elt", "key", "value"):
            v = getattr(node, f, None)
            if v is not None:
                self.visit(v)
        self.scopes.pop()

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = _comp

    # ── 读取 ──
    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            if node.id not in BUILTINS and not any(node.id in s for s in self.scopes):
                self.out.add((node.lineno, node.id))


def iter_py(target: str):
    if os.path.isfile(target):
        yield target
        return
    for dp, dn, fn in os.walk(target):
        dn[:] = [d for d in dn if d not in (".venv", "__pycache__", "node_modules")]
        for f in fn:
            if f.endswith(".py"):
                yield os.path.join(dp, f)


def main() -> int:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    targets = sys.argv[1:] or [os.path.join(here, r) for r in ROOTS]
    bad = parse_err = files = 0
    for t in targets:
        for p in sorted(iter_py(t)):
            try:
                tree = ast.parse(open(p, encoding="utf-8").read(), p)
            except SyntaxError as exc:
                parse_err += 1
                print(f"{os.path.relpath(p, here)}:{exc.lineno}: 无法解析（{exc.msg}）")
                continue
            files += 1
            c = Checker(p)
            c.scopes[0] = module_bound(tree)
            c.visit(tree)
            for ln, name in sorted(c.out):
                bad += 1
                print(f"{os.path.relpath(p, here)}:{ln}: 未定义名 `{name}`")
    print(f"check_undefined_names: {'PASS' if not (bad or parse_err) else 'FAIL'}（{files} 个文件，未定义名 {bad} 处，"
          f"无法解析 {parse_err} 处）")
    return 1 if (bad or parse_err) else 0


if __name__ == "__main__":
    sys.exit(main())
