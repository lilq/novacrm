"""AI 问数服务（I7；PRD §5.8〔R40〕；AI_DESIGN §7.4；A7 a7_analyst）。

流程：自然语言 → LLM 生成只读 SQL → sqlglot 安全层校验并强制 LIMIT 1000 → 以 novacrm_nl2sql_ro
在 READ ONLY 事务中执行 → 表格 + 口径说明；审计原始与改写后的 SQL。

- 执行只走只读角色 novacrm_nl2sql_ro：只授 v_nl_* / v_crm_quote_visible 安全视图；基表不授权
- BEGIN READ ONLY + statement_timeout=5s + work_mem 上限（PostgreSQL 的 WITH 可内嵌写语句，
  仅靠语句前缀白名单拦不住——必须在只读事务里以只读角色执行）
- 数据范围经视图裁剪：scope=1 时按 app.nl_owner 只出本人负责的数据
- 无把握时明确说数据不足，不编数：模型给不出 SQL、或 SQL 被安全层拒绝两轮 → 提示改用内置报表
本模块不 import ai/（分层约束）：LLM 经 infra 网关；工具调用与运行账本由 api 组装层完成。
"""
from __future__ import annotations

import time
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from infra.cache import get_valkey
from infra.db import get_engine
from infra.llm_gateway import LlmUnavailable, chat_completion
from infra.llm_json import parse_json_object
from infra.log import get_logger
from infra.snowflake import new_id
from modules.identity.service import PrincipalContext

from .catalog import ALLOWED_VIEWS, AGENT_ID, DISPLAY_ROWS, ROUTE_KEY, ROW_LIMIT, SKILL_TAG, SKILL_VERSION, STATEMENT_TIMEOUT, schema_text
from .guard import NlSqlRejected, validate_and_rewrite

log = get_logger("nl2sql")
MAX_QUESTION = 500
FAIL_STREAK_KEY = "nl2sql:fail:{tenant}:{user}"


def system_prompt() -> str:
    return (
        "你是 NovaCRM 的数据分析师，负责把业务问题翻译成一条 PostgreSQL 只读查询。\n"
        "只能使用下列只读视图及其列；不要使用任何其他表、视图或系统目录。\n"
        "只输出 JSON 对象：{\"sql\": \"<一条 SELECT 语句或 null>\", \"note\": \"<一句话说明取数口径，或数据不足的原因>\", "
        "\"tables\": [\"用到的视图名\"]}\n"
        "硬规则：\n"
        "1) 无法用给定视图回答，或问题涉及删除/修改/权限/未审定报价/个人敏感信息时，sql 置 null，"
        "note 说明「数据不足」——不得编造数字或口径。\n"
        "2) 金额单位是元；时间比较用日期字面量（如 '2026-01-01'）。\n"
        "3) 不要自己加 LIMIT（系统会强制加上限）。\n"
        "4) 只输出 JSON，不要解释。\n"
        "可查询视图：\n" + schema_text()
    )


async def generate_sql(tenant_id: int, question: str, run_id: int, *, retry_note: str | None = None):
    """调 LLM 生成 SQL（经 infra 网关，100% 过 Gateway）；返回 (llm_result, 解析后的 dict)。"""
    today = datetime.now(UTC).date().isoformat()
    user = f"今天是 {today}。业务问题：{question}"
    if retry_note:
        user += f"\n\n上一版 SQL 未通过安全校验：{retry_note}\n请只改用允许的视图与函数后重新输出（仍只输出 JSON）。"
    result = await chat_completion(tenant_id=tenant_id, route_key=ROUTE_KEY, system=system_prompt(),
                                   user_content=user, temperature=0.0, max_tokens=900, response_json=True,
                                   agent_id=AGENT_ID, skill_version=SKILL_VERSION, run_id=run_id,
                                   state_truncated=False)  # 〔MM45〕判定类调用：问题与语义层完整给出
    return result, (parse_json_object(result.content) or {})


def validate(sql) -> tuple[str, list[str]]:
    """安全层入口（供路由在工具 handler 之外再校验一次；类型不合规即拒）。"""
    return validate_and_rewrite(sql if isinstance(sql, str) else "")


async def run_readonly(*, tenant_id: int, owner_user_id: int | None, sql: str) -> dict:
    """以 novacrm_nl2sql_ro 在只读事务中执行已通过校验的 SQL。"""
    async with get_engine().connect() as conn:
        trans = await conn.begin()
        try:
            # 必须是事务内第一条语句：READ ONLY 之后再执行任何查询
            await conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            await conn.execute(text("SET LOCAL ROLE novacrm_nl2sql_ro"))
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
            await conn.execute(text("SELECT set_config('statement_timeout', :to, true)"), {"to": STATEMENT_TIMEOUT})
            await conn.execute(text("SELECT set_config('work_mem', '16MB', true)"))
            if owner_user_id is not None:
                await conn.execute(text("SELECT set_config('app.nl_owner', :o, true)"), {"o": str(owner_user_id)})
            res = await conn.execute(text(sql))
            columns = list(res.keys())
            rows = [dict(r) for r in res.mappings().fetchmany(ROW_LIMIT + 1)]  # fetchmany 是同步方法
        finally:
            await trans.rollback()  # 只读：无需提交，显式回滚释放角色与 GUC
    return {"columns": columns, "rows": rows[:ROW_LIMIT], "row_count": len(rows),
            "truncated": len(rows) > DISPLAY_ROWS, "display_rows": DISPLAY_ROWS, "limit": ROW_LIMIT}


async def _streak(tenant_id: int, user_id: int, rejected: bool) -> int:
    """连续被拒计数（1 小时窗口）：达到 2 次提示改用内置报表（PRD §5.8）。"""
    try:
        v = get_valkey()
        key = FAIL_STREAK_KEY.format(tenant=tenant_id, user=user_id)
        if not rejected:
            await v.delete(key)
            return 0
        n = int(await v.incr(key) or 1)
        await v.expire(key, 3600)
        return n
    except Exception:
        return 0


async def _semantic_conflict_hit(session, tenant_id: int, sql: str) -> dict | None:
    """B-R07 口径冲突检查：生成的 SQL 命中的视图列存在**多条生效口径** → 返回冲突信息（问数拒绝）。

    语义层唯一生效由部分唯一索引兜底；冲突态出现于「双人各录了一条」（历史数据/索引豁免窗口），
    此时答案的口径不可信——返回「口径冲突，交人工裁决」而不猜（〔K12〕原案）。
    """
    from sqlalchemy import text as _t

    rows = (await session.execute(_t(
        "SELECT view_name, column_name, count(*) AS n FROM semantic_metric "
        "WHERE status = 1 AND deleted_at IS NULL AND tenant_id IN (:t, 0) "
        "AND view_name IN (SELECT regexp_split_to_table(unnest(regexp_matches(:sql, '(v_nl_[a-z_]+)'), 'g')), '') "
        "GROUP BY view_name, column_name HAVING count(*) > 1 LIMIT 1"),
        {"t": tenant_id, "sql": sql})).first()
    if rows:
        return {"view": rows.view_name, "column": rows.column_name, "count": rows.n}
    return None


async def ask(session: AsyncSession, p: PrincipalContext, question: str) -> dict:
    """主入口：生成 → 校验（不过则带原因重试一次）→ 由调用方经工具注册表执行。"""
    question = (question or "").strip()
    if not 4 <= len(question) <= MAX_QUESTION:
        raise ValueError("问题长度须为 4–500 字")
    t0 = time.perf_counter()
    run_id = new_id()

    # ── C-R06 SMQ 优先路径：模型只出语义查询 → 确定性编译（无 SQL 通道；失败回退直出 SQL 老路径）──
    from .smq import SmqError, compile_smq, parse_smq

    llm, data, sql_raw, note, rewritten, tables, turns = None, {}, None, "", None, [], 1
    try:
        smq_llm = await chat_completion(
            tenant_id=p.tenant_id, route_key="qa.nl2sql", system=(
                "你是语义查询编译器的前端。把用户问题转成 SMQ 语义查询 JSON："
                '{"view": "v_nl_opportunity|v_nl_customer|v_nl_lead|v_nl_contract|v_nl_receivable'
                '|v_nl_activity|v_nl_task|v_nl_member|v_crm_quote_visible", '
                '"metrics": [], "group_by": ["列"], '
                '"filters": [{"column": "列", "op": "=|!=|>|>=|<|<=|in|like", "value": ...}], '
                '"time_range": {"column": "时间列", "from": "...", "to": "..."}, '
                '"order_by": {"column": "列", "dir": "desc"}, "limit": 100}。'
                "列名必须用资料里给的列。只输出 JSON。"),
            user_content=f"用户问题：{question}\n\n可用视图与列口径：\n{schema_text()}",
            temperature=0.0, max_tokens=500, response_json=True,
            agent_id=AGENT_ID, skill_version=SKILL_VERSION, state_truncated=False,
        )
        smq = parse_smq(smq_llm.content)
        rewritten = compile_smq(smq)
        llm = smq_llm
        turns = 1
    except (SmqError, Exception) as exc:  # SMQ 失败回退直出 SQL 老路径（降级显式：note 记录）
        note_smq = f"SMQ 回退：{type(exc).__name__}"
        llm, data = await generate_sql(p.tenant_id, question, run_id)
        sql_raw, note = data.get("sql"), str(data.get("note") or "") + f"｜{note_smq}"
        rewritten = None
    if rewritten:
        tables = [rewritten.split("FROM")[1].strip().split()[0].strip('"')]
        sql_raw = rewritten
    else:
        pass
    # 老路径（SMQ 失败时 rewritten=None → 下方原逻辑处理 sql_raw/data）

    try:
        if sql_raw is None:
            raise NlSqlRejected("数据不足")  # 模型明确表示答不了——同样按「不给数」处理，不重试
        rewritten, tables = validate_and_rewrite(str(sql_raw))
        rejected = None
    except NlSqlRejected as exc:
        rejected = str(exc.reason)
        if str(sql_raw).strip():
            llm, data = await generate_sql(p.tenant_id, question, run_id, retry_note=rejected)
            turns = 2
            sql_raw, note = data.get("sql"), str(data.get("note") or "")
            try:
                if sql_raw is None:
                    raise NlSqlRejected("数据不足")
                rewritten, tables = validate_and_rewrite(str(sql_raw))
                rejected = None
            except NlSqlRejected as exc2:
                rejected = str(exc2.reason)
            # B-R07 口径冲突检查（第四道闸之后）：命中多口径列 → 拒答「口径冲突」交人裁决
            if rejected is None and rewritten:
                conflict = await _semantic_conflict_hit(session, p.tenant_id, rewritten)
                if conflict:
                    rejected = (f"口径冲突：{conflict['view']}.{conflict['column']} 存在 {conflict['count']} 条"
                                f"生效口径，答案口径不可信——请人工裁决后重试")
                    rewritten, tables = None, []
    latency = int((time.perf_counter() - t0) * 1000)
    streak = await _streak(p.tenant_id, p.user_id, rejected is not None)
    return {
        "run_id": run_id, "question": question, "sql_original": sql_raw, "note": note,
        "sql": rewritten if rejected is None else None, "tables": tables if rejected is None else [],
        "rejected_reason": rejected, "turns": turns,
        "suggest_reports": rejected is not None and streak >= 2,
        "llm": {"tokens_in": llm.tokens_in, "tokens_out": llm.tokens_out, "model": llm.model,
                "cost": (llm.cost or 0),  # B-W04
                "endpoint_id": llm.endpoint_id, "latency_ms": llm.latency_ms,
                "first_token_ms": llm.first_token_ms},
        "latency_ms": latency, "allowed_views": sorted(ALLOWED_VIEWS),
    }


__all__ = ["AGENT_ID", "SKILL_TAG", "SKILL_VERSION", "LlmUnavailable", "ask", "run_readonly", "validate"]
