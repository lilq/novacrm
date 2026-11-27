"""演示业务数据种子（P1-09 / §7.9 bootstrap 第三段）：演示租户的线索/商机/合同/回款/任务。

用途：C/D 阶段端到端演示与验收（触发器卡片、周报环比、质量页指标）都需要非零业务数据；
此前核查时 crm_lead/opportunity/contract 全 0，文档端到端结果不可复现。
写入走既有 crm service（create_lead/establish_lead/create_contract/create_task/create_activity）
——非空约束（lead_unique_code）、审计留痕、撞单校验与路由同源，不自拼 ORM 行。
幂等：按 (tenant, ext.demo_seed) 查重，重复执行跳过。
用法：docker exec novacrm-api python scripts/seed_demo_business.py（或 make bootstrap）
"""
from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, text

from infra.db import bind_tenant, dispose_engine, get_session_factory
from infra.security import hash_password
from modules.crm.models import CrmLead, CrmReceivables, CrmReceivablesPlan
from modules.crm import service as crm
from modules.identity.models import SysMembership, SysRole, SysTenant, SysUser

TENANT_NAME = "演示集团"
ADMIN_EMAIL = "demo@nova.cn"
ADMIN_PASSWORD = "Demo1234"


async def _ensure_admin(factory, tenant_id: int) -> tuple[int, str]:
    """演示管理员 + 成员关系（幂等）；返回 (user_id, realname)。"""
    async with factory() as session:
        user = (await session.execute(select(SysUser).where(SysUser.email == ADMIN_EMAIL))).scalar_one_or_none()
        if user is None:
            user = SysUser(id=0, email=ADMIN_EMAIL, password_hash=hash_password(ADMIN_PASSWORD),
                           realname="演示管理员", status=1, creator_id=0, creator_name="seed-demo")
            from infra.snowflake import new_id

            user.id = new_id()
            session.add(user)
            await session.flush()
        mem = (await session.execute(select(SysMembership).where(
            SysMembership.tenant_id == tenant_id, SysMembership.user_id == user.id))).scalar_one_or_none()
        if mem is None:
            from infra.snowflake import new_id

            role = (await session.execute(select(SysRole).where(SysRole.tenant_id == tenant_id))).scalars().first()
            mem = SysMembership(id=new_id(), tenant_id=tenant_id, user_id=user.id, status=1)
            session.add(mem)
            await session.flush()
            if role is not None:
                from modules.identity.models import SysMembershipRole

                session.add(SysMembershipRole(id=new_id(), membership_id=mem.id, role_id=role.id,
                                              creator_id=0, creator_name="seed-demo"))
        await session.commit()
        return user.id, user.realname or "演示管理员"


async def main() -> int:
    factory = get_session_factory()
    async with factory() as session:
        tenant = (await session.execute(select(SysTenant).where(SysTenant.name == TENANT_NAME))).scalar_one_or_none()
        if tenant is None:
            print(f"种子目标租户「{TENANT_NAME}」不存在——先跑 scripts/seed.py（身份/组织种子）")
            return 1
        tid = tenant.id
        exists = (await session.execute(text(
            "SELECT count(*) FROM crm_lead WHERE tenant_id = :t "
            "AND ext::text LIKE '%demo_seed%' AND deleted_at IS NULL"), {"t": tid})).scalar()
        if int(exists or 0) > 0:
            print(f"演示业务数据已存在（lead 含 demo_seed 标记 {exists} 条）——跳过（幂等）")
            return 0
    uid, uname = await _ensure_admin(factory, tid)
    actor = (uid, uname)
    now = datetime.now(UTC)

    async with factory() as session:
        await bind_tenant(session, tid)
        # ---- 线索（覆盖状态/来源/时间分布——周报环比与巡检卡需要跨周期数据）----
        leads = []
        for i in range(12):
            lead = await crm.create_lead(session, tid, actor, {
                "project_name": f"演示项目{i:02d}（{['市政道路', '幕墙工程', '机电安装'][i % 3]}）",
                "source_type": (1, 3, 7)[i % 3],
                "intent_amount": (50 + i * 20) * 10000.0,
                "region": ("华东", "华南")[i % 2],
            })
            lead.status = (0, 1, 2)[i % 3]  # 3（已立项）由下方 establish 真实流转
            lead.gmt_create_time = now - timedelta(days=2 + i * 2)  # 本周与上周都有新建（周报环比）
            lead.ext = {"demo_seed": True}
            leads.append(lead)
        await session.flush()

        # ---- 立项 6 条（客户+联系人+商机三对象真实生成——C-R01/D-01 同链路）----
        opps = []
        for i in range(6):
            lead = leads[i]
            customer, _contact, opp = await crm.establish_lead(
                session, tid, lead.id, actor, customer_name=f"演示客户{i:02d}建设集团")
            opp.stage_code = ("valid", "bidding", "won")[i % 3]
            opp.end_type = (None, None, 1)[i % 3]
            opp.gmt_modify_time = now - timedelta(days=(2, 9)[i % 2])  # 本周赢单 3 / 上周赢单 3（周报环比）
            opp.ext = {"demo_seed": True}
            customer.ext = {"demo_seed": True}
            opps.append(opp)
        await session.flush()

        # ---- 合同（走 create_contract：审计留痕；欠款字段与路由同源）----
        contracts = []
        for i, opp in enumerate(opps[:3]):
            c = await crm.create_contract(session, tid, actor, {
                "opp_id": opp.id, "customer_id": opp.customer_id,
                "name": f"演示合同{i:02d}施工总承包", "money": (300 + i * 100) * 10000.0,
                "sign_date": now - timedelta(days=8 + i * 2)})
            c.lifecycle_status, c.check_status = 1, 2  # 生效 + 审批通过（路由外补状态——种子面）
            c.gmt_create_time = now - timedelta(days=8 + i * 2)  # 本周 1 份 + 上周 2 份
            c.ext = {"demo_seed": True}
            contracts.append(c)
            session.add(CrmReceivablesPlan(
                id=int(f"{c.id % (10**17)}") + i + 1, tenant_id=tid, contract_id=c.id, period_no=1,
                money=(100 + i * 30) * 10000.0, return_date=now + timedelta(days=15),
                status=0, creator_id=uid, creator_name=uname))
            # 回款实收：本周 1 笔 + 上周 2 笔（receivable_sum 环比出数）
            session.add(CrmReceivables(
                id=c.id + 500, tenant_id=tid, contract_id=c.id, money=(30 + i * 10) * 10000.0,
                return_type=1, check_status=2,
                creator_id=uid, creator_name=uname,
                gmt_create_time=now - timedelta(days=(2, 9)[i % 2])))
        await session.flush()

        # ---- 任务（走 create_task：1 条今日到期 + 2 条逾期——daily_prep/overdue 卡有料）----
        for i in range(3):
            t = await crm.create_task(session, tid, actor, {
                "title": f"演示任务{i:02d}：提交{'技术方案' if i % 2 else '报价文件'}"})
            t.deadline = now + timedelta(hours=6) if i == 0 else now - timedelta(days=i + 1)
            if i > 0:
                t.status = 2  # 逾期（规则 task_overdue 的既有态语义）
            t.ext = {"demo_seed": True}

        # ---- 跟进时间线 ----
        await crm.create_activity(session, tid, actor, {
            "activity_type": 1, "activity_type_id": leads[6].id,
            "content": "演示种子：初次电话沟通，客户意向明确，下周上门拜访"})
        await session.commit()
    await dispose_engine()
    print("演示业务数据 seed 完成：线索 12 / 立项三对象 6 / 合同 3 / 回款 3 / 任务 3 / 跟进 1（幂等标记 ext.demo_seed）")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
