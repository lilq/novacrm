"""I0 种子数据（docker exec api python scripts/seed.py）。

- 演示租户 + 5 内置角色 + 组织树 + 部门/成员
- 性能基线：1 万条线索（列表 P95<500ms / 详情 P95<800ms 基准种子，BUILD_ITERATIONS §3）
- 幂等：按租户名查重，重复执行跳过
"""

from __future__ import annotations

import asyncio
import os
import random
import sys
from datetime import UTC, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import select  # noqa: E402

from infra.db import get_session_factory  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from infra.security import hash_password  # noqa: E402
from modules.identity.models import SysDept, SysMembership, SysMembershipRole, SysRole, SysTenant, SysUser  # noqa: E402
from modules.identity.service import seed_builtin_roles, seed_default_stage_template  # noqa: E402
from modules.crm.models import CrmLead, CrmTask  # noqa: E402

PERF_LEADS = 10_000
PROJECT_TYPES = ["市政道路", "房建总包", "装修装饰", "机电安装", "园林景观", "桥梁工程", "管网改造"]
INDUSTRIES = ["智能制造", "数字经济", "现代服务", "新能源"]


async def main() -> None:
    factory = get_session_factory()
    async with factory() as session:
        tenant = (await session.execute(select(SysTenant).where(SysTenant.name == "演示集团"))).scalar_one_or_none()
        if tenant is None:
            tenant = SysTenant(id=new_id(), name="演示集团", type=1, status=1, creator_id=0, creator_name="seed")
            session.add(tenant)
            await session.flush()

            admin = SysUser(id=new_id(), email="demo@nova.cn", password_hash=hash_password("Demo1234"), realname="演示管理员", creator_id=0, creator_name="seed")
            ms = SysMembership(id=new_id(), tenant_id=tenant.id, user_id=admin.id, status=1, creator_id=0, creator_name="seed")
            session.add_all([admin, ms])
            await session.flush()
            await seed_builtin_roles(session, tenant.id)
            await seed_default_stage_template(session, tenant.id)
            admin_role = (await session.execute(select(SysRole).where(SysRole.tenant_id == tenant.id, SysRole.code == "tenant_admin"))).scalar_one()
            session.add(SysMembershipRole(id=new_id(), tenant_id=tenant.id, membership_id=ms.id, role_id=admin_role.id, creator_id=0, creator_name="seed"))

            dept = SysDept(id=new_id(), tenant_id=tenant.id, parent_id=None, name="市场部", path="/", leader_user_id=admin.id, creator_id=0, creator_name="seed")
            session.add(dept)
            await session.flush()
            dept.path = f"/{dept.id}"
            ms.dept_id = dept.id
            await session.commit()
            print(f"seed: tenant={tenant.id} admin={admin.email}/Demo1234")

        lead_count = (await session.execute(select(CrmLead.id).where(CrmLead.tenant_id == tenant.id).limit(1).with_only_columns(lambda c: 0))) if False else None
        existing = (await session.execute(select(CrmLead.id).where(CrmLead.tenant_id == tenant.id).limit(1))).scalar_one_or_none()
        if existing is None:
            now = datetime.now(UTC)
            rows = []
            for i in range(PERF_LEADS):
                stale = random.random() < 0.15
                status = random.choice([0, 0, 0, 1, 1, 2, 3, 4])
                created = now - timedelta(days=random.randint(0, 120), hours=random.randint(0, 23))
                rows.append(
                    CrmLead(
                        id=new_id(), tenant_id=tenant.id,
                        lead_unique_code=f"L{created:%Y%m%d}{i:05d}",
                        project_name=f"{random.choice(PROJECT_TYPES)}{random.choice(['改造', '新建', '扩建'])}项目{i:05d}",
                        source_type=random.choice([1, 2, 3, 5, 6, 7]),
                        intent_amount=random.randint(50, 8000) * 10000,
                        owner_user_id=None,
                        contact_name=f"联系人{i % 500}",
                        contact_mobile_mask=f"138****{i % 10000:04d}",
                        tender_code=f"TB-{created:%Y}-{i:05d}" if random.random() < 0.6 else None,
                        industry=random.choice(INDUSTRIES),
                        project_type=random.choice(PROJECT_TYPES),
                        status=status,
                        last_time=created - timedelta(days=20 if stale else random.randint(0, 5)),
                        last_content="例行跟进" if status == 1 else None,
                        gmt_create_time=created,
                        ext={"stale": stale, "seed": True},
                        creator_id=0, creator_name="seed", actor_type=4,
                    )
                )
            session.add_all(rows)
            # 逾期任务样本（规则验证）
            for i in range(20):
                session.add(
                    CrmTask(
                        id=new_id(), tenant_id=tenant.id, title=f"逾期样本任务{i}",
                        deadline=now - timedelta(days=1 + i),
                        owner_user_id=(await session.execute(select(SysUser.id).where(SysUser.email == "demo@nova.cn"))).scalar_one(),
                        status=0, creator_id=0, creator_name="seed", actor_type=4,
                    )
                )
            await session.commit()
            print(f"seed: {PERF_LEADS} leads + 20 overdue tasks（tenant={tenant.id}）")
        else:
            print("seed: leads 已存在，跳过")


if __name__ == "__main__":
    asyncio.run(main())
