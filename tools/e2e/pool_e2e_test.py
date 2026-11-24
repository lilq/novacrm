"""公海（I2 基础版）E2E：flag 门控 → 自动回收 → 列表/领取/冷却/退回 → 〔R13〕豁免。"""
from __future__ import annotations

import json
import subprocess
import sys
import time

import httpx

from e2e_common import RetryingClient

BASE = "http://localhost/api/v1"
TS = str(int(time.time()))[-6:]
ADMIN_EMAIL = f"pool_admin_{TS}@e2e.cn"
REP_EMAIL = f"pool_rep_{TS}@e2e.cn"
PASSWORD = "QaPass1234"

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""))


def run_rules(tenant_id: str) -> list:
    trig = f"""
import asyncio, json
import rules
from infra.db import tenant_session  # I7 RLS：规则作业须带租户上下文
from rules.engine import run_all_rules

async def main():
    async with tenant_session(int({tenant_id})) as s:
        rs = await run_all_rules(s, int({tenant_id}))
        print(json.dumps([{{'r': x.rule_code, 'ok': x.ok, 'n': x.affected}} for x in rs]))

asyncio.run(main())
"""
    out = subprocess.run(["docker", "exec", "-i", "novacrm-api", "python", "-"],
                         input=trig, capture_output=True, text=True, timeout=60)
    try:
        return json.loads(out.stdout.strip().splitlines()[-1])
    except Exception:
        print("  rules stdout:", out.stdout[:300], "stderr:", out.stderr[:300])
        return []


def main() -> int:
    c = RetryingClient(timeout=30)
    r = c.post(f"{BASE}/auth/register", json={
        "tenant_name": f"公海E2E{TS}", "admin_email": ADMIN_EMAIL, "admin_password": PASSWORD, "admin_name": "公海管理员"})
    tenant_id = r.json()["data"]["tenant_id"]
    tok = c.post(f"{BASE}/auth/login", json={"email": ADMIN_EMAIL, "password": PASSWORD}).json()["data"]["access_token"]
    H = {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tenant_id}

    # 1. flag 默认关闭 → 403 POOL.DISABLED
    r = c.get(f"{BASE}/pool/leads", headers=H)
    check("P1 flag 默认关闭 → 403 POOL.DISABLED", r.status_code == 403 and "POOL.DISABLED" in r.text, r.text[:120])

    # 开启公海开关
    r = c.post(f"{BASE}/flags/set", headers=H, json={"flag_key": "ff_pool_rules", "enabled": True})
    check("P2 开启 ff_pool_rules", r.status_code == 200)

    # 2. 建两条线索 + 一个客户（含进行中商机的客户做 R13 豁免）
    leads = []
    for name in ("公海超期线索A", "公海超期线索B"):
        rr = c.post(f"{BASE}/leads", headers=H, json={"project_name": name, "contact_name": "联系人", "contact_mobile": "13800000000"})
        leads.append(rr.json()["data"]["id"])
    rr = c.post(f"{BASE}/customers", headers=H, json={"customer_name": "豁免城建集团"})
    cust_id = rr.json()["data"]["id"]
    rr = c.post(f"{BASE}/opportunities", headers=H, json={
        "project_name": "豁免集团进行中项目", "customer_id": cust_id, "estimate_bid_date": "2026-12-20T09:00:00"})
    opp_id = rr.json()["data"]["id"]

    # 3. 客户先置保护期外（新领取才有保护期；直建客户 protect_until 为空）——把客户的跟进时间调旧：
    #    客户有进行中商机 → R13 豁免，即使超 30 天也不回收。
    #    为让商机跟进时间超窗，直接把商机/客户的 last_time 改旧（DB 层准备）。
    prep = f"""
import asyncio
from datetime import datetime, timedelta, timezone as tz
from sqlalchemy import update
from infra.db import tenant_session  # I7 RLS：规则作业须带租户上下文
from modules.crm.models import CrmCustomer, CrmOpportunity, CrmLead

async def main():
    old = datetime.now(tz.utc) - timedelta(days=40)
    async with tenant_session(int({tenant_id})) as s:  # I7 RLS：数据准备须带租户上下文
        await s.execute(update(CrmCustomer).where(CrmCustomer.id == int({cust_id})).values(last_time=old))
        await s.execute(update(CrmOpportunity).where(CrmOpportunity.id == int({opp_id})).values(last_time=old))
        await s.execute(update(CrmLead).where(CrmLead.id.in_([int({leads[0]}), int({leads[1]})])).values(assigned_at=datetime.now(tz.utc) - timedelta(days=10)))
        await s.commit()
asyncio.run(main())
"""
    subprocess.run(["docker", "exec", "-i", "novacrm-api", "python", "-"], input=prep, capture_output=True, text=True, timeout=60)

    # 4. 触发规则 → 线索入池；客户因 R13 豁免不入池
    rs = run_rules(tenant_id)
    pool_rule = next((x for x in rs if x["r"] == "pool_recall"), None)
    check("P3 pool_recall 规则执行成功", pool_rule is not None and pool_rule["ok"], str(rs))
    check("P4 线索被自动回收（affected≥2）", pool_rule is not None and pool_rule["n"] >= 2, str(pool_rule))

    r = c.get(f"{BASE}/pool/leads", headers=H)
    rows = r.json().get("data", [])
    ids = [x["id"] for x in rows]
    check("P5 线索公海列表含两条线索", all(i in ids for i in leads), f"{len(rows)} 条")
    r2 = c.get(f"{BASE}/pool/customers", headers=H)
    cust_ids = [x["id"] for x in r2.json().get("data", [])]
    check("P6 〔R13〕进行中商机客户不入客户公海", cust_id not in cust_ids, str(cust_ids))

    # 5. 原负责人（admin）领取 → 冷却期内被拒
    r = c.post(f"{BASE}/pool/leads/{leads[0]}/claim", headers=H)
    check("P7 原负责人冷却期内领取被拒 422", r.status_code == 422 and "冷却" in r.text, r.text[:160])

    # 6. 新成员可领取
    c.post(f"{BASE}/org/members", headers=H, json={"email": REP_EMAIL, "realname": "公海销售", "password": PASSWORD, "role_codes": ["sales_rep"]})
    rep_login = c.post(f"{BASE}/auth/login", json={"email": REP_EMAIL, "password": PASSWORD}).json()["data"]
    rep_tok, rep_uid = rep_login["access_token"], rep_login["user"]["id"]
    H2 = {"Authorization": f"Bearer {rep_tok}", "X-Tenant-Id": tenant_id}
    r = c.post(f"{BASE}/pool/leads/{leads[0]}/claim", headers=H2)
    check("P8 新成员领取成功", r.status_code == 200, r.text[:120])

    # 领取后从公海列表消失、进入 rep 的线索列表、状态回到待处理
    ids_after = [x["id"] for x in c.get(f"{BASE}/pool/leads", headers=H).json().get("data", [])]
    check("P9 领取后移出公海", leads[0] not in ids_after)
    mine = next((x for x in c.get(f"{BASE}/leads", headers=H2).json()["data"] if x["id"] == leads[0]), None)
    check("P10 领取进入 rep 我的线索（owner=rep）", mine is not None and str(mine["owner_user_id"]) == rep_uid)

    # 7. rep 手动退回 → 重新入池，且 rep 进入冷却
    r = c.post(f"{BASE}/pool/leads/{leads[0]}/return", headers=H2)
    check("P11 负责人退回公海成功", r.status_code == 200, r.text[:120])
    r = c.post(f"{BASE}/pool/leads/{leads[0]}/claim", headers=H2)
    check("P12 退回后本人冷却期内再领被拒", r.status_code == 422 and "冷却" in r.text, r.text[:160])
    # admin 冷却已过？admin 的冷却在步骤3回收时开始（默认7天）——同样被拒
    r = c.post(f"{BASE}/pool/leads/{leads[0]}/claim", headers=H)
    check("P13 admin 冷却期内领取同样被拒", r.status_code == 422, r.text[:120])

    # 8. 退回接口越权：非负责人不可退
    r = c.post(f"{BASE}/pool/leads/{leads[1]}/return", headers=H2)
    check("P14 非负责人退回被拒 404", r.status_code == 404, r.text[:120])

    fails = [x for x in results if not x[1]]
    print(f"\n===== 公海 E2E：{len(results) - len(fails)}/{len(results)} 通过 =====")
    for name, _, detail in fails:
        print(f"  [FAIL] {name} —— {detail}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
