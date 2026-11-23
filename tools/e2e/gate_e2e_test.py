"""阶段准入闸门 E2E（对齐业务流程 v2）：有效项目→投标中→已开标→中标/失标终态。

覆盖：顺序闸（防跳阶段）/ 投标三要素补全 / 开标闸 / 终态报告归档闸（中标/失标分析报告）
/ 输单原因必填 / 报告归档后置终态（stage 同步 won/lost）。
"""
from __future__ import annotations

import sys
import time

import httpx

from e2e_common import RetryingClient

BASE = "http://localhost/api/v1"
TS = str(int(time.time()))[-6:]
EMAIL = f"gate_{TS}@e2e.cn"
PASSWORD = "QaPass1234"

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""))


def main() -> int:
    c = RetryingClient(timeout=30)
    d = c.post(f"{BASE}/auth/register", json={
        "tenant_name": f"闸门E2E{TS}", "admin_email": EMAIL, "admin_password": PASSWORD, "admin_name": "闸管员"}).json()["data"]
    tid = d["tenant_id"]
    tok = c.post(f"{BASE}/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()["data"]["access_token"]
    H = {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tid}
    cust = c.post(f"{BASE}/customers", headers=H, json={"customer_name": "闸门建设集团"}).json()["data"]

    # 1. 立项必填预计投标时间（legacy PRD §5.3 有效项目定义）
    r = c.post(f"{BASE}/opportunities", headers=H, json={"project_name": "闸门幕墙项目", "customer_id": cust["id"]})
    check("G0 立项缺预计投标时间 422", r.status_code == 422, r.text[:120])
    opp = c.post(f"{BASE}/opportunities", headers=H, json={
        "project_name": "闸门幕墙项目", "customer_id": cust["id"], "estimate_bid_date": "2026-12-20T09:00:00"}).json()["data"]
    oid = opp["id"]

    # 2. I6（ADR-030）：bidding 升级 system_driven——人工拖入被拒（字段闸保留给系统路径）
    r = c.post(f"{BASE}/opportunities/{oid}/stage", headers=H, json={"stage_code": "bidding"})
    check("G1 投标中 system_driven：人工拖入被拒 422",
          r.status_code == 422 and "系统驱动阶段" in r.text, r.text[:140])

    # 3. 顺序闸：valid → opened（跳阶段，差 2 格）——顺序闸仍先于 system_driven 说明生效
    r = c.post(f"{BASE}/opportunities/{oid}/stage", headers=H, json={"stage_code": "opened"})
    m2 = r.json().get("detail", {}).get("missing", [])
    check("G3 跳阶段被顺序闸拦截", r.status_code == 422 and any(x["field"] == "_order" for x in m2), str(m2)[:120])

    # 4. 正向路径（I6 投标申请驱动）：建投标申请 → 负责人受理 → 商机自动进投标中
    c.post(f"{BASE}/flags/set", headers=H, json={"flag_key": "ff_bid", "enabled": True})
    c.patch(f"{BASE}/opportunities/{oid}", headers=H, json={"bidding_type": 1, "tender_opening_time": "2026-12-25T09:00:00"})
    r = c.post(f"{BASE}/bid/requests", headers=H, json={"opp_id": int(oid), "tender_name": f"闸门幕墙招标{TS}"})
    ok_bid = r.status_code == 201
    check("G4a 投标申请发起 201（撞单校验通过）", ok_bid, r.text[:120])
    if ok_bid:
        req_id = r.json()["data"]["id"]
        r = c.post(f"{BASE}/bid/requests/{req_id}/accept", headers=H, json={})
        check("G4b 投标部受理 200", r.status_code == 200, r.text[:100])
        r = c.get(f"{BASE}/opportunities/{oid}", headers=H)
        check("G4 受理后商机自动进投标中（system_driven）",
              r.status_code == 200 and r.json()["data"]["stage_code"] == "bidding", r.text[:100])

    # 5. 已开标（已过投标中 + 开标时间已填）
    r = c.post(f"{BASE}/opportunities/{oid}/stage", headers=H, json={"stage_code": "opened"})
    check("G5 进已开标", r.status_code == 200 and r.json()["data"]["stage_code"] == "opened", r.text[:100])

    # 6. 置中标终态：无分析报告 → 拦截
    r = c.post(f"{BASE}/opportunities/{oid}/end", headers=H, json={"end_type": 1})
    m3 = r.json().get("detail", {}).get("missing", [])
    check("G6 无中标报告置终态被拦", r.status_code == 422 and any(x["type"] == "report" for x in m3), str(m3)[:140])

    # 6b. 摘要不足 10 字 → 422 中文提示
    r = c.post(f"{BASE}/opportunities/{oid}/win-loss-report", headers=H, json={
        "type": 1, "summary": "撒旦法师打发收到"})
    body = r.json()
    errs = (body.get("detail") or body).get("errors", [])
    msg0 = errs[0].get("msg") if errs and isinstance(errs[0], dict) else (errs[0] if errs else "")
    check("G6b 摘要不足 10 字 → 中文提示", r.status_code == 422 and "至少 10 个字" in str(msg0), f"{r.status_code}: {str(msg0)[:80]}")

    # 7. 归档中标分析报告 → 置中标成功（stage 同步 won + report_archived）
    r = c.post(f"{BASE}/opportunities/{oid}/win-loss-report", headers=H, json={
        "type": 1, "summary": "报价水平占优，资质与技术方案完全匹配业主需求，客户关系基础扎实，成功中标。",
        "price_review": "低于均价 5%", "qualification": "甲级全匹配", "technology": "方案评分第一", "competitor": "长期合作基础"})
    check("G7 归档中标分析报告 201", r.status_code == 201, r.text[:120])
    r = c.post(f"{BASE}/opportunities/{oid}/end", headers=H, json={"end_type": 1})
    check("G8 报告归档后置中标成功（stage=won）",
          r.status_code == 200 and r.json()["data"]["stage_code"] == "won" and r.json()["data"]["end_type"] == 1, r.text[:120])

    # 8. 失标流程：第二商机（投标申请受理进投标中 → 开标 → 失标报告 → 输单原因必填）
    opp2 = c.post(f"{BASE}/opportunities", headers=H, json={
        "project_name": "闸门管网项目", "customer_id": cust["id"],
        "estimate_bid_date": "2026-12-22T09:00:00", "bidding_type": 2, "tender_opening_time": "2026-12-26T09:00:00"}).json()["data"]
    req2 = c.post(f"{BASE}/bid/requests", headers=H, json={"opp_id": int(opp2["id"]), "tender_name": f"闸门管网招标{TS}"}).json()["data"]
    c.post(f"{BASE}/bid/requests/{req2['id']}/accept", headers=H, json={})
    c.post(f"{BASE}/opportunities/{opp2['id']}/stage", headers=H, json={"stage_code": "opened"})
    r = c.post(f"{BASE}/opportunities/{opp2['id']}/end", headers=H, json={"end_type": 2})
    m4 = r.json().get("detail", {}).get("missing", [])
    check("G9 失标须报告+输单原因", r.status_code == 422 and
          {x["field"] for x in m4} == {"_win_loss_report", "close_reason_code"}, str(m4)[:140])
    c.post(f"{BASE}/opportunities/{opp2['id']}/win-loss-report", headers=H, json={
        "type": 2, "summary": "价格差距明显且资质等级低于竞争对手，信息获取时机偏晚导致方案仓促，失标。",
        "price_review": "高出均价 12%", "qualification": "缺一级资质", "competitor": "竞对本地化优势强"})
    r = c.post(f"{BASE}/opportunities/{opp2['id']}/end", headers=H, json={
        "end_type": 2, "close_reason_code": "price", "end_reason": "价格高出对手 12%，客户预算受限"})
    check("G10 失标报告+原因齐备后置失标成功（stage=lost）",
          r.status_code == 200 and r.json()["data"]["stage_code"] == "lost", r.text[:120])

    fails = [x for x in results if not x[1]]
    print(f"\n===== 闸门 E2E：{len(results) - len(fails)}/{len(results)} 通过 =====")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
