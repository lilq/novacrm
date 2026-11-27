"""语义层 seed（B-R07 三表：指标 / 维度 / 术语；P1-08 第二评审补充版）。

口径来源 = modules/nl2sql/catalog.py 的 VIEWS（代码常量是语义层的**前身**——一次迁移入表，
此后口径变更走语义层 REST（maker-checker），代码常量保持为 fallback（AI_KB §10 一致性）。

P1-08（2026-11-27 核查）：原 seed 只写 SemanticMetric（66 条），semantic_dim / semantic_term
恒空——「本月、环比、大客户」等维度词/术语没有口径，C-R06 语义层三表设计不完整。本版补齐：
- semantic_dim：time / region / owner / stage 四类维度（枚举值→含义映射 values_json）；
- semantic_term：常用业务别名 → 指标/维度映射（问数问题归一）。
全部幂等（存在即跳过），可重复执行；用法：docker exec novacrm-api python scripts/seed_semantic.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from infra.db import bind_tenant, get_session_factory, get_engine, dispose_engine
from infra.snowflake import new_id
from modules.nl2sql.catalog import VIEWS
from modules.semantic.models import SemanticDim, SemanticMetric, SemanticTerm

# 维度口径（B-R07：time/region/owner/stage 四类起步；values_json = 枚举值→含义）
DIMS = [
    ("时间-按月", "v_nl_opportunity", "gmt_create_time", "按月聚合（YYYY-MM）；问数「本月/上月/近30天」落到时间过滤",
     {"grain": "month", "examples": ["本月", "上月", "近7天", "近30天", "本季度", "今年"]}),
    ("地区", "v_nl_customer", "region", "客户地区（文本维度）；「华东/华南」等按 region 过滤",
     {"examples": ["华东", "华南", "华北", "西南"]}),
    ("负责人", "v_nl_customer", "owner_name", "客户负责人；「我的/某人的」落到 owner 过滤",
     {"examples": ["我的", "我负责的"]}),
    ("商机阶段", "v_nl_opportunity", "stage_code", "阶段码枚举→含义（TECH §4.3 六态）",
     {"valid": "有效项目", "bidding": "投标中", "opened": "已开标", "won": "中标", "lost": "失标", "closed": "合同签订"}),
    ("线索状态", "v_nl_lead", "status", "线索状态枚举→含义",
     {"0": "待处理", "1": "跟进中", "2": "培育中", "3": "已立项"}),
    ("线索来源", "v_nl_lead", "source_type", "线索来源编号（基线开源 CRM兼容）",
     {"1": "官网", "2": "400电话", "3": "转介绍", "7": "导入", "": "其他/未标注"}),
]

# 业务术语 →（维度名 / 视图列）映射（问数问题归一；target 在 dim 落库后回填 id）
TERMS = [
    ("本月", "dim", "时间-按月", ["当月", "这个月", "近30天"]),
    ("上月", "dim", "时间-按月", ["上个月", "上一月"]),
    ("大客户", "metric", "v_nl_opportunity:estimate_amount", ["重点客户", "头部客户"]),  # 按商机预估金额排序的口径别名
    ("中标", "dim", "商机阶段", ["赢单", "赢标"]),
    ("已立项", "dim", "线索状态", ["立项"]),
    ("回款", "metric", "v_nl_receivable:money", ["收款", "实收"]),
    ("合同额", "metric", "v_nl_contract:money", ["签约额", "合同金额"]),
]


async def main() -> int:
    factory = get_session_factory()
    eng = get_engine()
    # 平台级 seed：内置口径是**平台级资产**(所有租户同口径)——落 tenant_id=0 全局行，
    # 只读查询时各租户 UNION 平台行（问数冲突检查按租户→回退平台行）。
    from sqlalchemy import text

    async with factory() as session:
        await bind_tenant(session, 0)
        n_m = n_d = n_t = 0
        metric_ids: dict[tuple[str, str], int] = {}
        # ---- 1) 指标（9 视图逐列展开 = 66 条；幂等）----
        for view, (desc, cols) in VIEWS.items():
            for col, label in cols.items():
                row = (await session.execute(
                    select(SemanticMetric.id).where(
                        SemanticMetric.tenant_id == 0, SemanticMetric.view_name == view,
                        SemanticMetric.column_name == col, SemanticMetric.status == 1))).first()
                if row:
                    metric_ids[(view, col)] = row[0]
                    continue
                m = SemanticMetric(
                    id=new_id(), tenant_id=0, name=label, view_name=view, column_name=col,
                    description=f"{desc} · {label}", status=1,
                    creator_id=0, creator_name="system-seed")
                session.add(m)
                session.flush()
                metric_ids[(view, col)] = m.id
                n_m += 1
        # ---- 2) 维度（time/region/owner/stage 四类 + 线索枚举；幂等）----
        dim_ids: dict[str, int] = {}
        for name, view, col, desc, values in DIMS:
            row = (await session.execute(
                select(SemanticDim.id).where(
                    SemanticDim.tenant_id == 0, SemanticDim.view_name == view,
                    SemanticDim.column_name == col, SemanticDim.status == 1))).first()
            if row:
                dim_ids[name] = row[0]
                continue
            d = SemanticDim(
                id=new_id(), tenant_id=0, name=name, view_name=view, column_name=col,
                values_json=values, description=desc, status=1,
                creator_id=0, creator_name="system-seed")
            session.add(d)
            session.flush()
            dim_ids[name] = d.id
            n_d += 1
        # ---- 3) 术语（同义词 → 指标/维度；幂等）----
        for name, kind, target_key, synonyms in TERMS:
            exists = (await session.execute(
                select(SemanticTerm.id).where(
                    SemanticTerm.tenant_id == 0, SemanticTerm.name == name,
                    SemanticTerm.status == 1))).first()
            if exists:
                continue
            if kind == "dim":
                target_id = dim_ids.get(target_key)
            else:
                view, col = target_key.split(":", 1)
                target_id = metric_ids.get((view, col))
            if target_id is None:
                print(f"  跳过术语「{name}」：目标 {target_key} 不在指标/维度集")
                continue
            session.add(SemanticTerm(
                id=new_id(), tenant_id=0, name=name, target_id=target_id,
                synonyms=synonyms, description=f"业务术语：{name}（{kind}）",
                status=1, creator_id=0, creator_name="system-seed"))
            n_t += 1
        await session.commit()
        total = (await session.execute(text(
            "SELECT (SELECT count(*) FROM semantic_metric WHERE status=1 AND deleted_at IS NULL), "
            "(SELECT count(*) FROM semantic_dim WHERE status=1 AND deleted_at IS NULL), "
            "(SELECT count(*) FROM semantic_term WHERE status=1 AND deleted_at IS NULL)"))).first()
        print(f"seed 完成：新增 指标 {n_m} / 维度 {n_d} / 术语 {n_t}；"
              f"现总量 指标 {total[0]} / 维度 {total[1]} / 术语 {total[2]}")
    await dispose_engine()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
