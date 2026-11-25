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


def _ident(col: str, view: str) -> str:
    """列名白名单：必须在该视图已知列内（防模型造列——列名拼 SQL 前的最后闸）。"""
    if not _ID.match(col) or col not in VIEWS.get(view, (None, {}))[1]:
        raise SmqError(f"列 {col} 不在视图 {view} 的已知口径内")
    return f'"{col}"'


def compile_smq(smq: SMQ) -> str:
    """SMQ → 方言 SQL（确定性；输出仍必经 guard.validate_and_rewrite 双保险）。"""
    cols = VIEWS.get(smq.view)
    if cols is None:
        raise SmqError(f"视图 {smq.view} 不在允许清单（ALLOWED_VIEWS）")
    sel: list[str] = []
    for c in smq.group_by + ([smq.order_by.column] if smq.order_by and smq.order_by.column not in smq.group_by else []):
        sel.append(_ident(c, smq.view))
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
        sql += f" ORDER BY {_ident(smq.order_by.column, smq.view)} {smq.order_by.dir.upper()}"
    sql += f" LIMIT {min(smq.limit, 1000)}"
    return sql
