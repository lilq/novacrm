"""NL2SQL 安全层（AI_DESIGN §7.4；PRD §5.8〔R40〕；CONTRACTS §3.4）——sqlglot AST 校验。

可配置降级不可行：以下规则是代码常量，不读任何租户配置。
- 单条语句，且只能是 SELECT（可带 CTE / UNION）
- 函数**白名单**（比黑名单更严）：未登记函数一律拒——pg_sleep / pg_read_file / lo_* / dblink* /
  set_config / current_setting / pg_terminate_backend 等天然不在白名单内
- 关系**白名单**：只能引用语义层登记的只读视图；禁止 schema 限定、禁止子查询之外的任何写语句
- 禁止：DDL/DML/事务控制/SET/GRANT/EXECUTE/COPY/SELECT INTO/FOR UPDATE、参数占位符、
  会话身份函数（session_user / current_user）
- 强制 LIMIT 1000：没有 LIMIT 就加，超过 1000 就压到 1000（由代码改写，不信任模型）
"""
from __future__ import annotations

import sqlglot
from sqlglot import exp

from .catalog import ALLOWED_VIEWS, ROW_LIMIT

MAX_SQL_CHARS = 4000

# 允许的函数（按 sqlglot 的函数名；大小写不敏感）
ALLOWED_FUNCS = frozenset("""
COUNT SUM AVG MIN MAX ROUND COALESCE NULLIF GREATEST LEAST ABS FLOOR CEIL CEILING MOD POWER SQRT
LOWER UPPER CONCAT CONCAT_WS LENGTH CHAR_LENGTH TRIM LTRIM RTRIM SUBSTRING REPLACE SPLIT_PART
DATE_TRUNC DATE_PART EXTRACT TO_CHAR TO_DATE TO_NUMBER CAST TRY_CAST
ROW_NUMBER RANK DENSE_RANK LAG LEAD NTILE STRING_AGG ARRAY_AGG
YEAR MONTH DAY WEEK QUARTER HOUR MINUTE SECOND NOW CURRENT_DATE CURRENT_TIMESTAMP
CASE IF LOG EXP SIGN DIV TRUNCATE POSITION LEFT RIGHT REPEAT
""".split())

# 按名称解析：不同 sqlglot 小版本的类名略有出入，存在的才进禁止表（缺的类说明该版本不会产出该节点）
_FORBIDDEN_NODE_NAMES = (
    "Insert", "Update", "Delete", "Merge", "Drop", "Create", "Alter", "AlterTable", "Command", "Transaction",
    "Commit", "Rollback", "Set", "Grant", "Execute", "Into", "Lock", "Use", "Pragma", "Refresh", "Truncate",
    "Analyze", "Attach", "Detach", "Call", "Parameter", "SessionParameter", "SessionUser", "CurrentUser",
)
_FORBIDDEN_NODES = tuple(getattr(exp, n) for n in _FORBIDDEN_NODE_NAMES if hasattr(exp, n))
_missing = [n for n in _FORBIDDEN_NODE_NAMES if not hasattr(exp, n)]
assert not {"Insert", "Update", "Delete", "Drop", "Create", "Command", "Transaction", "Lock", "Into", "Parameter"} & set(_missing), \
    f"sqlglot 版本缺少关键节点类：{_missing}（安全层前提失效）"

_TOP_LEVEL = (exp.Select, exp.Union, exp.Intersect, exp.Except)

# sqlglot 新版（26.x）把布尔连接词也归为 Func 子类（sql_name() 返回 AND/OR）——它们是操作符
# 不是函数，不进函数白名单判定（否则所有多条件查询全被「不允许的函数：AND」拒）。
# 双保险回归用例（C-R06）在真模型路径前抓住的潜伏缺陷。
_OPERATOR_FUNC_NODES = tuple(n for n in (getattr(exp, "And", None), getattr(exp, "Or", None),
                                         getattr(exp, "Not", None)) if n is not None)


class NlSqlRejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _limit_value(tree) -> int | None:
    limit = tree.args.get("limit")
    if limit is None:
        return None
    expr = limit.expression if isinstance(limit, exp.Limit) else limit
    try:
        return int(expr.this)  # Literal.number → this 为字符串形式的整数
    except (AttributeError, TypeError, ValueError):
        return -1  # 无法识别的 LIMIT（如绑定参数/表达式）→ 按违规处理并压到上限


def validate_and_rewrite(sql: str) -> tuple[str, list[str]]:
    """校验并改写模型给出的 SQL；返回 (改写后的 SQL, 引用的视图)。任何不合规即抛 NlSqlRejected。"""
    if not isinstance(sql, str) or not sql.strip():
        raise NlSqlRejected("SQL 为空")
    sql = sql.strip()
    if len(sql) > MAX_SQL_CHARS or "\x00" in sql:
        raise NlSqlRejected("SQL 过长或含非法字符")
    try:
        statements = [s for s in sqlglot.parse(sql.rstrip(";"), read="postgres") if s is not None]
    except sqlglot.errors.ParseError as exc:
        raise NlSqlRejected(f"SQL 无法解析：{str(exc)[:120]}") from exc
    if len(statements) != 1:
        raise NlSqlRejected("只允许单条语句")
    tree = statements[0]
    if not isinstance(tree, _TOP_LEVEL):
        raise NlSqlRejected("只允许 SELECT 查询")
    tables: list[str] = []
    # 同一条语句内定义的 CTE 名可作为 FROM 对象（它们本身不访问任何未登记的关系）
    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for node in tree.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise NlSqlRejected(f"不允许的语法：{type(node).__name__}")
        if isinstance(node, exp.Func) and not isinstance(node, _OPERATOR_FUNC_NODES):
            name = (node.sql_name() if not isinstance(node, exp.Anonymous) else str(node.name)).upper()
            if name not in ALLOWED_FUNCS:
                raise NlSqlRejected(f"不允许的函数：{name}")
        if isinstance(node, exp.Table):
            if node.db or node.catalog:  # db = schema 名，catalog = 库名
                raise NlSqlRejected("不允许带 schema 限定")
            name = node.name.lower()
            if name in cte_names:
                continue
            if name not in ALLOWED_VIEWS:
                raise NlSqlRejected(f"不允许查询的表或视图：{name}（只能查询语义层登记的只读视图）")
            if name not in tables:
                tables.append(name)
    if not tables:
        raise NlSqlRejected("SQL 未引用任何数据视图")
    # 强制 LIMIT 1000
    cur = _limit_value(tree)
    if cur is None or cur < 0 or cur > ROW_LIMIT:
        tree.set("limit", exp.Limit(expression=exp.Literal.number(ROW_LIMIT)))
    return tree.sql(dialect="postgres"), tables
