"""SMQ 语义中间表示 + 确定性编译器（C-R06，arXiv:2606.31041；设计 v2.2 §6.4）。

模型只输出 SMQ（语义查询：指标/维度/过滤/时间窗/粒度/上限），**不再产 SQL**——
SQL 由编译器从 VIEWS 列口径确定性生成（与〔D29〕AST 白名单显式对齐：编译输出仍过
guard.validate_and_rewrite 形成「编译+校验」双保险）。

SMQ schema（Pydantic）：
  {"view": "v_nl_opportunity", "metrics": ["estimate_amount"], "group_by": ["stage_code"],
   "filters": [{"column": "stage_code", "op": "=", "value": "bidding"}],
   "time_range": {"column": "created_at", "from": "2026-01-01", "to": "2026-12-31"},
   "order_by": {"column": "estimate_amount", "dir": "desc"}, "limit": 100}

硬约束：
- view ∈ ALLOWED_VIEWS；metrics/dims/filters 列必须在该视图的**已知列**内（不造列）
- 编译出的 SQL 必经 guard.validate_and_rewrite（AST 白名单/只读角色/LIMIT 1000 仍在）
- 口径冲突（B-R07 语义层多口径列）→ 拒答「口径冲突」交人裁
"""
from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field, ValidationError

from .catalog import VIEWS


class SmqFilter(BaseModel):
    column: str
    op: str = Field(pattern=r"^(=|!=|>|>=|<|<=|in|like)$")
    value: str | int | float | list[str | int | float]


class SmqTimeRange(BaseModel):
    column: str
    from_: str | None = Field(default=None, alias="from")
    to: str | None = Field(default=None, alias="to")

    model_config = {"populate_by_name": True}


class SmqOrder(BaseModel):
    column: str
    dir: str = Field(default="desc", pattern=r"^(asc|desc)$")


class SMQ(BaseModel):
    """语义查询中间表示——模型的全部输出面（无 SQL 通道）。"""

    view: str
    metrics: list[str] = Field(default_factory=list)      # 聚合列（count/sum/avg 由编译器定）
    group_by: list[str] = Field(default_factory=list)
    filters: list[SmqFilter] = Field(default_factory=list)
    time_range: SmqTimeRange | None = None
    order_by: SmqOrder | None = None
    limit: int = Field(default=100, ge=1, le=1000)


class SmqError(ValueError):
    code = "SMQ.INVALID"


def parse_smq(raw: str | dict) -> SMQ:
    """模型输出 → SMQ（ValidationError 转可读回执）。"""
    if isinstance(raw, str):
        # 剥围栏/取 JSON（与 llm_json 同思路，这里本地化避免模块跨界）
        s = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.S | re.I)
        try:
            raw = json.loads(s)
        except json.JSONDecodeError as exc:
            raise SmqError(f"SMQ 不是合法 JSON：{exc}") from exc
    try:
        return SMQ.model_validate(raw)
    except ValidationError as exc:
        raise SmqError(f"SMQ 结构非法：{exc.errors()[:3]}") from exc


_ID = re.compile(r"^[a-z_][a-z0-9_]*$")
# 显式聚合前缀（模型可点名算子；不带前缀的纯列名由编译器按列口径分类——算术由代码做）
_METRIC_RE = re.compile(r"^(count|sum|avg|min|max)(?::([a-z_][a-z0-9_]*))?$")
# 口径文本 → 默认聚合：金额类 SUM、比率类 AVG、其余 COUNT（确定性分类，不调模型）
_AGG_BY_DESC = (("元", "SUM"), ("率", "AVG"), ("%", "AVG"))


def _ident(col: str, view: str) -> str:
    """列名白名单：必须在该视图已知列内（防模型造列——列名拼 SQL 前的最后闸）。"""
    if not _ID.match(col) or col not in VIEWS.get(view, (None, {}))[1]:
        raise SmqError(f"列 {col} 不在视图 {view} 的已知口径内")
    return f'"{col}"'


def _metric_expr(metric: str, view: str) -> str:
    """单个 metric → 聚合表达式（确定性编译：count / sum:col / avg:col / 纯列名按口径分类）。"""
    m = _METRIC_RE.match(metric.strip().lower())
    if m:
        fn, col = m.group(1), m.group(2)
        if fn == "count" and col is None:
            return "COUNT(*) AS \"count\""
        if col is None:
            raise SmqError(f"聚合 {fn} 需要列名（如 {fn}:{'money'}）")
        return f"{fn.upper()}({_ident(col, view)}) AS \"{metric}\""
    col = _ident(metric, view)  # 纯列名：先过白名单，再按列口径文本定聚合
    desc = VIEWS.get(view, (None, {}))[1].get(metric, "")
    for token, fn in _AGG_BY_DESC:
        if token in desc:
            return f"{fn}({col}) AS \"{metric}\""
    return f"COUNT({col}) AS \"{metric}\""


def compile_smq(smq: SMQ) -> str:
    """SMQ → 方言 SQL（确定性；输出仍必经 guard.validate_and_rewrite 双保险）。"""
    cols = VIEWS.get(smq.view)
    if cols is None:
        raise SmqError(f"视图 {smq.view} 不在允许清单（ALLOWED_VIEWS）")
    sel: list[str] = []
    # metrics 聚合优先（C-R06 收尾：模型点名指标 → 编译器出确定性聚合）
    metric_cols: dict[str, str] = {}  # 指标底层列 → 聚合表达式（供 ORDER BY 排聚合结果用）
    for mtc in smq.metrics:
        expr = _metric_expr(mtc, smq.view)
        sel.append(expr)
        base = _METRIC_RE.match(mtc.strip().lower())
        if base and base.group(2):
            metric_cols[base.group(2)] = expr.rsplit(" AS ", 1)[0]
    if not sel and not smq.group_by and smq.order_by:
        sel.append(_ident(smq.order_by.column, smq.view))  # 仅排序无分组：明细列形态
    for c in smq.group_by:
        expr = _ident(c, smq.view)
        if expr not in sel:
            sel.append(expr)
    if not sel:
        sel = ["*"]
    sql = f"SELECT {', '.join(sel)} FROM {smq.view}"
    where: list[str] = []
    for f in smq.filters:
        col = _ident(f.column, smq.view)
        if f.op == "in":
            vals = ", ".join(
                str(v) if isinstance(v, (int, float)) else f"'{str(v)}'"
                for v in (f.value if isinstance(f.value, list) else [f.value]))
            where.append(f"{col} IN ({vals})")
        elif f.op == "like":
            where.append(f"{col} LIKE '%{str(f.value).replace(chr(39), '')}%'")
        else:
            v = f.value
            where.append(f"{col} {f.op} '{v}'" if isinstance(v, str) else f"{col} {f.op} {v}")
    tr = smq.time_range
    if tr:
        tcol = _ident(tr.column, smq.view)
        if tr.from_:
            where.append(f"{tcol} >= '{tr.from_}'")
        if tr.to:
            where.append(f"{tcol} <= '{tr.to}'")
    if where:
        sql += " WHERE " + " AND ".join(where)
    if smq.group_by:
        sql += " GROUP BY " + ", ".join(_ident(c, smq.view) for c in smq.group_by)
    if smq.order_by:
        ocol = smq.order_by.column
        if smq.group_by and ocol in metric_cols:
            sql += f" ORDER BY {metric_cols[ocol]} {smq.order_by.dir.upper()}"  # 排聚合指标：用聚合表达式
        elif ocol in smq.group_by or not smq.group_by:
            sql += f" ORDER BY {_ident(ocol, smq.view)} {smq.order_by.dir.upper()}"
        else:
            # 带分组时排序列必须在分组列或指标内（否则 PG 报 GROUP BY 错——编译期确定性拒绝，不猜）
            raise SmqError(f"排序列 {ocol} 不在分组列/指标内")
    sql += f" LIMIT {min(smq.limit, 1000)}"
    return sql
