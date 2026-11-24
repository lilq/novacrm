"""I2 批次2 E2E：通知中心（站内信+WS 推送）、商机阶段校验、scheduler 自动调度。"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time

import httpx

from e2e_common import RetryingClient

BASE = "http://localhost/api/v1"
TS = str(int(time.time()))[-6:]
ADMIN_EMAIL = f"ntf_admin_{TS}@e2e.cn"
REP_EMAIL = f"ntf_rep_{TS}@e2e.cn"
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
        print("  rules err:", out.stdout[:200], out.stderr[:200])
        return []


def main() -> int:
    c = RetryingClient(timeout=30)
    r = c.post(f"{BASE}/auth/register", json={
        "tenant_name": f"通知E2E{TS}", "admin_email": ADMIN_EMAIL, "admin_password": PASSWORD, "admin_name": "通知管理员"})
    d = r.json()["data"]
    tenant_id = d["tenant_id"]
    tok = c.post(f"{BASE}/auth/login", json={"email": ADMIN_EMAIL, "password": PASSWORD}).json()["data"]
    tok_a, admin_id = tok["access_token"], tok["user"]["id"]
    HA = {"Authorization": f"Bearer {tok_a}", "X-Tenant-Id": tenant_id}

    # 成员 rep
    c.post(f"{BASE}/org/members", headers=HA, json={"email": REP_EMAIL, "realname": "通知销售", "password": PASSWORD, "role_codes": ["sales_rep"]})
    rep_login = c.post(f"{BASE}/auth/login", json={"email": REP_EMAIL, "password": PASSWORD}).json()["data"]
    tok_r, rep_id = rep_login["access_token"], rep_login["user"]["id"]
    HR = {"Authorization": f"Bearer {tok_r}", "X-Tenant-Id": tenant_id}

    # 1. 派任务给 rep → rep 站内信 + WS 实时推送
    ws_recv: dict = {}

    async def ws_receive_then_create():
        import websockets
        uri = f"ws://localhost/ws?token={tok_r}&X-Tenant-Id={tenant_id}"
        async with websockets.connect(uri, open_timeout=5) as ws:
            # 先建任务（另一连接触发推送），再等 WS 帧
            def _create():
                c.post(f"{BASE}/tasks", headers=HA, json={"title": "通知E2E任务", "owner_user_id": int(rep_id), "deadline": "2026-12-01T00:00:00Z"})
            await asyncio.get_event_loop().run_in_executor(None, _create)
            try:
                frame = await asyncio.wait_for(ws.recv(), timeout=10)
                ws_recv["frame"] = json.loads(frame)
            except asyncio.TimeoutError:
                ws_recv["frame"] = None

    asyncio.run(ws_receive_then_create())
    frame = ws_recv.get("frame") or {}
    check("N1 WS 实时推送收到 notification 事件", frame.get("type") == "notification" and "通知E2E任务" in (frame.get("title") or ""), str(frame)[:160])

    r = c.get(f"{BASE}/inbox/messages", headers=HR)
    body = r.json()
    unread0 = body.get("unread", 0)
    n_task = next((x for x in body.get("data", []) if x["category"] == "task_assigned"), None)
    check("N2 rep 站内信含 task_assigned（未读）", n_task is not None and not n_task["read"] and unread0 >= 1,
          f"unread={unread0}")

    # 2. 已读单条 → unread 归零；read-all
    if n_task:
        c.post(f"{BASE}/inbox/messages/{n_task['id']}/read", headers=HR)
    unread1 = c.get(f"{BASE}/inbox/messages", headers=HR).json().get("unread", -1)
    check("N3 单条已读后 unread=0", unread1 == 0, f"unread={unread1}")

    # 越权读：admin 不可标记 rep 的消息
    if n_task:
        r = c.post(f"{BASE}/inbox/messages/{n_task['id']}/read", headers=HA)
        check("N4 非收件人标记已读 404", r.status_code == 404, str(r.status_code))

    # 3. 公海领取通知：flag 开 → 建 line → 回收 → rep 领取 → admin 收 pool_claimed
    c.post(f"{BASE}/flags/set", headers=HA, json={"flag_key": "ff_pool_rules", "enabled": True})
    lead = c.post(f"{BASE}/leads", headers=HA, json={"project_name": "通知公海线索", "contact_name": "赵六"}).json()["data"]
    prep = f"""
import asyncio
from datetime import datetime, timedelta, timezone as tz
from sqlalchemy import update
from infra.db import tenant_session  # I7 RLS：规则作业须带租户上下文
from modules.crm.models import CrmLead
async def main():
    async with tenant_session(int({tenant_id})) as s:
        await s.execute(update(CrmLead).where(CrmLead.id == int({lead['id']})).values(assigned_at=datetime.now(tz.utc) - timedelta(days=10)))
        await s.commit()
asyncio.run(main())
"""
    subprocess.run(["docker", "exec", "-i", "novacrm-api", "python", "-"], input=prep, capture_output=True, text=True, timeout=60)
    run_rules(tenant_id)
    r = c.post(f"{BASE}/pool/leads/{lead['id']}/claim", headers=HR)
    check("N5 rep 领取成功", r.status_code == 200, r.text[:100])
    admin_msgs = c.get(f"{BASE}/inbox/messages", headers=HA).json().get("data", [])
    n_pool = next((x for x in admin_msgs if x["category"] == "pool_claimed"), None)
    check("N6 admin 收到 pool_claimed 通知", n_pool is not None, str([x["category"] for x in admin_msgs]))

    # 4. 商机阶段校验：非法 stage 422；合法 stage 200（含时间线）
    cust = c.post(f"{BASE}/customers", headers=HA, json={"customer_name": "通知阶段客户"}).json()["data"]
    opp = c.post(f"{BASE}/opportunities", headers=HA, json={
        "project_name": "阶段校验项目", "customer_id": cust["id"], "estimate_bid_date": "2026-12-20T09:00:00",
        "bidding_type": 1, "tender_opening_time": "2026-12-25T09:00:00"}).json()["data"]
    r = c.post(f"{BASE}/opportunities/{opp['id']}/stage", headers=HA, json={"stage_code": "bogus_stage"})
    check("N7 非法 stage 422", r.status_code == 422, r.text[:120])
    # I6（ADR-030）：投标中为 system_driven——人工拖入被拒；正向路径走投标申请受理
    c.post(f"{BASE}/flags/set", headers=HA, json={"flag_key": "ff_bid", "enabled": True})
    req = c.post(f"{BASE}/bid/requests", headers=HA,
                 json={"opp_id": int(opp["id"]), "tender_name": f"通知E2E招标{TS}"}).json()["data"]
    r = c.post(f"{BASE}/bid/requests/{req['id']}/accept", headers=HA, json={})
    check("N8 投标中 system_driven：受理自动推进", r.status_code == 200, r.text[:120])
    tl = c.get(f"{BASE}/opportunities/{opp['id']}", headers=HA).json()["data"].get("timeline", [])
    check("N9 阶段推进写时间线", any(a.get("category") == "stage_change" for a in tl), str(len(tl)))

    fails = [x for x in results if not x[1]]
    print(f"\n===== 通知/看板 E2E：{len(results) - len(fails)}/{len(results)} 通过 =====")
    for name, _, detail in fails:
        print(f"  [FAIL] {name} —— {detail}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
