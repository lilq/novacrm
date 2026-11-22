"""每日简报 E2E：flag 门控 → 四类简报项（逾期任务/线索到期/承诺到期/客户久联）→ 一键记录。"""
from __future__ import annotations

import subprocess
import sys
import time

import httpx

from e2e_common import RetryingClient

BASE = "http://localhost/api/v1"
TS = str(int(time.time()))[-6:]
EMAIL = f"brief_{TS}@e2e.cn"
PASSWORD = "QaPass1234"

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""))


def main() -> int:
    c = RetryingClient(timeout=30)
    d = c.post(f"{BASE}/auth/register", json={
        "tenant_name": f"简报E2E{TS}", "admin_email": EMAIL, "admin_password": PASSWORD, "admin_name": "简报管理员"}).json()["data"]
    tid = d["tenant_id"]
    login = c.post(f"{BASE}/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()["data"]
    tok, uid = login["access_token"], login["user"]["id"]
    H = {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tid}

    # 1. 默认关闭
    r = c.get(f"{BASE}/brief", headers=H)
    check("B1 默认关闭 403 BRIEF.DISABLED", r.status_code == 403 and "BRIEF.DISABLED" in r.text, r.text[:100])

    # 2. 开启（租户级默认）
    r = c.post(f"{BASE}/flags/set", headers=H, json={"flag_key": "ff_daily_brief", "enabled": True})
    check("B2 开启 ff_daily_brief", r.status_code == 200 and r.json()["data"]["scope"] == "tenant", r.text[:100])

    # 3. 造四类数据：逾期任务 / 超期线索 / 到期承诺 / 久未联系客户
    c.post(f"{BASE}/tasks", headers=H, json={"title": "简报逾期任务", "deadline": "2020-01-01T00:00:00Z"})
    lead = c.post(f"{BASE}/leads", headers=H, json={"project_name": "简报超期线索", "contact_name": "孙七"}).json()["data"]
    cust = c.post(f"{BASE}/customers", headers=H, json={"customer_name": "简报久联客户"}).json()["data"]
    prep = f"""
import asyncio
from datetime import datetime, timedelta, timezone as tz
from sqlalchemy import update
from sqlalchemy.orm import attributes
from infra.db import get_session_factory
from modules.crm.models import CrmLead, CrmCustomer, CrmActivity
async def main():
    old = datetime.now(tz.utc) - timedelta(days=10)
    f = get_session_factory()
    async with f() as s:
        await s.execute(update(CrmLead).where(CrmLead.id == int({lead['id']})).values(assigned_at=old, last_time=old))
        await s.execute(update(CrmCustomer).where(CrmCustomer.id == int({cust['id']})).values(last_time=old - timedelta(days=25)))
        import time as _t
        s.add(CrmActivity(
            id=int(_t.time() * 1000) << 12 | 7, tenant_id=int({tid}), activity_type=1, activity_type_id=int({lead['id']}),
            category="follow", content="约定下周给方案", next_time=datetime.now(tz.utc) - timedelta(hours=2),
            creator_id=int({uid}), creator_name="简报管理员"))
        await s.commit()
asyncio.run(main())
"""
    prep_out = subprocess.run(["docker", "exec", "-i", "novacrm-api", "python", "-"], input=prep, capture_output=True, text=True, timeout=60)
    if prep_out.returncode != 0:
        raise RuntimeError(f"prep 失败: {prep_out.stderr[:300]}")

    r = c.get(f"{BASE}/brief", headers=H)
    body = r.json()
    types = [x["type"] for x in body.get("data", [])]
    check("B3 简报 200", r.status_code == 200, f"types={types}")
    check("B4 含逾期任务项", "overdue_task" in types)
    check("B5 含线索到期项", "lead_due" in types)
    check("B6 含承诺到期项", "commitment_due" in types, str(types))
    check("B7 含客户久联项", "customer_stale" in types, str(types))
    check("B8 每项带原因与建议", all(("reason" in x and "suggestion" in x) for x in body.get("data", [])))

    # 4. 一键记录（简报项 → POST /activities）后 lead_due 消失（last_time 刷新）
    lead_item = next(x for x in body["data"] if x["type"] == "lead_due")
    r = c.post(f"{BASE}/activities", headers=H, json={
        "activity_type": 1, "activity_type_id": lead_item["obj_id"], "content": "已电话回访（简报一键记录）"})
    check("B9 一键记录跟进 201", r.status_code == 201, r.text[:100])
    types_after = [x["type"] for x in c.get(f"{BASE}/brief", headers=H).json().get("data", [])]
    check("B10 跟进后该项从简报消失", "lead_due" not in types_after, str(types_after))

    subprocess.run(["docker", "exec", "novacrm-postgres", "psql", "-U", "novacrm_owner", "-d", "novacrm", "-c",
                    f"UPDATE sys_tenant SET status=0 WHERE id={tid}"], capture_output=True)
    fails = [x for x in results if not x[1]]
    print(f"\n===== 简报 E2E：{len(results) - len(fails)}/{len(results)} 通过 =====")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
