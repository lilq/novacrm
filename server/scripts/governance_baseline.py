"""governance_baseline.py：G0-5 治理列启动断言（先加列带默认值 → 回填 → 启用判定，〔O12④〕）。

断言（启动时/CI 可跑）：
  1. 全部业务表带 data_class/obj_principals/acl_epoch/taint/field_taint 五治理列且 NOT NULL 有默认值
  2. data_class IS NULL 行数 = 0（I0 建表即带默认值；若存在 NULL → 告警计数，判定按 L4/taint=3 处理）
  3. 应用角色无 BYPASSRLS（TECH 〔T3〕：novacrm_app 非 owner 无 BYPASSRLS——I7 RLS 启用前先锁角色语义）

机检依据：BUILD_CONTRACTS §2 G0-5「启动断言：回填未完成时 data_class IS NULL 行数 > 0 → 按 L4 处理并告警」。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # server/ 为包根

from sqlalchemy import text

GOVERNANCE_COLUMNS = ("data_class", "obj_principals", "acl_epoch", "taint", "field_taint")

# I0 落库的业务表（平台资产/统一身份除外：sys_user/sys_tenant/audit/flag/eval/domain_events 无 tenant_id 语义）
BUSINESS_TABLES = (
    "sys_membership", "sys_role", "sys_membership_role", "sys_dept",
    "crm_lead", "crm_lead_log", "crm_customer", "crm_customer_collaborator", "crm_contact",
    "crm_stage_template", "crm_opportunity_stage", "crm_opportunity", "crm_activity", "crm_task",
    "agent_runs", "ai_action", "rule_job_log",
)


async def main() -> int:
    from infra.db import get_engine

    # A-01（CI 载体）：门禁脚本必须快速失败——默认连接超时在「库不可达」时会挂住流水线，
    # 这里用 5s 超时 + 异常显式 FAIL（红），不做静默跳过。
    engine = get_engine(override_connect_args={"connect_timeout": 5})
    problems: list[str] = []
    try:
        async with engine.connect() as conn:
            # 1. 五治理列齐全且 NOT NULL
            for table in BUSINESS_TABLES:
                row = (
                    await conn.execute(
                        text(
                            "SELECT count(*) FROM information_schema.columns "
                            "WHERE table_name = :t AND column_name = ANY(:cols) AND is_nullable = 'NO'"
                        ),
                        {"t": table, "cols": list(GOVERNANCE_COLUMNS)},
                    )
                ).scalar()
                if row != len(GOVERNANCE_COLUMNS):
                    problems.append(f"{table}: 治理列不齐（{row}/{len(GOVERNANCE_COLUMNS)} 为 NOT NULL）")

            # 2. data_class IS NULL 行数（fail-closed：NULL 按 L4 处理并告警；I0 应为 0）
            nulls = 0
            for table in BUSINESS_TABLES:
                n = (await conn.execute(text(f"SELECT count(*) FROM {table} WHERE data_class IS NULL"))).scalar()
                nulls += n or 0
            if nulls > 0:
                problems.append(f"data_class IS NULL 行数 = {nulls} > 0：判定必须按 L4/taint=3 处理并触发告警（G0-5）")

            # 3. 应用角色无 BYPASSRLS
            rls = (
                await conn.execute(
                    text("SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user")
                )
            ).scalar()
            if rls:
                problems.append("应用数据库角色带 BYPASSRLS（TECH 〔T3〕禁止）")

            # 4. hnsw.iterative_scan 显式开启（A-P0-3 / A-06 /〔N98〕CI smoke check）：
            #    未显式设置 = HNSW 单线程迭代器，大表带过滤检索慢 3–5×，表现为「库里有却答没有」
            scan = (
                await conn.execute(text("SHOW hnsw.iterative_scan"))
            ).scalar()
            if scan not in ("relaxed_order", "on"):
                problems.append(
                    f"hnsw.iterative_scan = {scan!r}（要求 relaxed_order/on）——"
                    "迁移 b6f1c8a3e5d2 未生效或部署库非 novacrm（A-06 检索基线失效）")
    except Exception as exc:
        await engine.dispose()
        print(f"governance_baseline: FAIL（数据库不可达或查询失败：{type(exc).__name__}: {exc}）")
        return 1

    await engine.dispose()
    if problems:
        print(f"governance_baseline: FAIL（{len(problems)} 处）")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"governance_baseline: PASS（{len(BUSINESS_TABLES)} 表治理列齐全；NULL=0；无 BYPASSRLS）")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
