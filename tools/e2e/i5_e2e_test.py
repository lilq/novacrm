"""I5 E2E（ITERATIONS §8 验收面）：GATE-2 机检 / overlay 六键 / 商务审批链 / Plan 单轨 / auto_applied 撤销 / 导入向导。

前置：nginx :80；llama-server 可离线（Plan 路径走 keyword 兜底同样产 ai_plan）。
"""
from __future__ import annotations

import subprocess
import sys
import time

from e2e_common import RetryingClient

BASE = "http://localhost/api/v1"
TS = str(int(time.time()))[-6:]
EMAIL = f"i5_{TS}@e2e.cn"
REP_EMAIL = f"i5_rep_{TS}@e2e.cn"
    
REV_EMAIL = f"i5_rev_{TS}@e2e.cn"
PASSWORD = "QaPass1234"

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""))


def hdr(tok, tid):
    return {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tid}


def accept_plan(c, pid, headers, body=None):
    """确认 Plan；ff_stepup_grant on 时先签发并消费逐笔授权码（EV8 治理路径）。"""
    payload = dict(body or {})
    r = c.post(f"{BASE}/ai/gov/plans/{pid}/accept", headers=headers, json=payload)
    if r.status_code == 423 and "STEPUP.REQUIRED" in r.text:
        ch = c.post(f"{BASE}/ai/gov/plans/{pid}/authorize-challenge", headers=headers)
        code = (ch.json().get("data") or {}).get("code") if ch.status_code == 200 else None
        if code:
            r = c.post(f"{BASE}/ai/gov/plans/{pid}/accept", headers=headers,
                       json={**payload, "stepup_code": code})
    return r


def sql(session_sql: str) -> None:
    # 数据准备用 owner 角色：应用角色（novacrm_app）没有租户上下文时被 RLS 过滤成 0 行——
    # I7 开启 RLS 后该口径即「上下文缺失 → 查不到任何行」的实证（即便 SQL 里显式写了 tenant_id）
    p = subprocess.run(["docker", "exec", "novacrm-postgres", "psql", "-U", "novacrm_owner", "-d", "novacrm",
                        "-tAc", session_sql], capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        print("  [WARN] SQL failed:", p.stderr[:160])


def main() -> int:
    c = RetryingClient(timeout=90)
    d = c.post(f"{BASE}/auth/register", json={
        "tenant_name": f"I5E2E{TS}", "admin_email": EMAIL, "admin_password": PASSWORD, "admin_name": "治理管理员"}).json()["data"]
    tid = d["tenant_id"]
    tok = c.post(f"{BASE}/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()["data"]["access_token"]
    H = hdr(tok, tid)

    # ===== GATE-2 机检（G2-1）：无 observe 记录 → 开 ff_auto_write 被拒并留痕 =====
    r = c.post(f"{BASE}/flags/set", headers=H, json={"flag_key": "ff_auto_write", "enabled": True})
    ok = r.status_code == 403 and "GATE2.NOT_SATISFIED" in r.text
    check("I5-1 GATE-2 机检：observe 未跑满 → 开 AUTO_WRITE 403 GATE2.NOT_SATISFIED", ok, f"{r.status_code} {r.text[:120]}")
    r = c.get(f"{BASE}/audit/logs?category=AI", headers=H)
    check("I5-1b 拒绝留痕审计（gate2.reject）", "gate2.reject" in r.text, r.text[:100])

    # ===== 商务审批链（P15/P16/P18）=====
    lead = c.post(f"{BASE}/leads", headers=H, json={"project_name": f"I5中标项目{TS}", "contact_name": "赵六"}).json()["data"]
    r = c.post(f"{BASE}/leads/{lead['id']}/establish", headers=H, json={"customer_name": f"I5客户{TS}"})
    opp_id = None
    for o in c.get(f"{BASE}/opportunities?page_size=50", headers=H).json()["data"]:
        if f"I5中标项目{TS}" in (o.get("project_name") or ""):
            opp_id = o["id"]
            break
    # 测试前置：商机置赢单阶段（绕过阶段推进闸门——真实闸门已在 I2 流程/E2E 验证；〔T9〕核心模板「赢单阶段」即可建合同）
    sql(f"UPDATE crm_opportunity SET stage_code = 'won' WHERE id = {opp_id} AND tenant_id = {tid}")
    opp = c.get(f"{BASE}/opportunities/{opp_id}", headers=H).json()["data"]
    r = c.post(f"{BASE}/contracts", headers=H, json={
        "opp_id": int(opp_id), "customer_id": int(opp["customer_id"]), "name": f"I5合同{TS}", "money": 500000})
    check("I5-3 中标商机建合同 201（〔T9〕前置）", r.status_code == 201, f"{r.status_code} {r.text[:100]}")
    contract_id = r.json()["data"]["id"]
    c.post(f"{BASE}/org/members", headers=H, json={"email": REV_EMAIL, "realname": "审批经理", "password": PASSWORD, "role_codes": ["sales_manager"]})
    tok_rev = c.post(f"{BASE}/auth/login", json={"email": REV_EMAIL, "password": PASSWORD}).json()["data"]["access_token"]
    HRV = hdr(tok_rev, tid)
    r = c.post(f"{BASE}/contracts/{contract_id}/submit", headers=H, json={})
    check("I5-3b 合同提交审批（check_status 0→1）", r.status_code == 200, f"{r.status_code} {r.text[:100]}")
    # 审批人解析：单节点 dept_manager 兜底=租户管理员（admin）；单管理员租户回退自审（ADR 登记）
    r = c.get(f"{BASE}/approvals/todo", headers=H)
    todo = r.json()["data"]
    ok = any(x["biz_type"] == "contract" and x["biz_id"] == contract_id for x in todo) if isinstance(todo, list) else False
    check("I5-3c 审批人待办可见（P18 待我审批，兜底=租户管理员）", ok, str(todo)[:100])
    r = c.post(f"{BASE}/approvals/{todo[0]['instance_id']}/decide", headers=H,
               json={"decision": "reject", "comment": ""})
    check("I5-3d 拒绝必填理由 422", r.status_code == 422, f"{r.status_code} {r.text[:80]}")
    r = c.post(f"{BASE}/approvals/{todo[0]['instance_id']}/decide", headers=H,
               json={"decision": "approve", "comment": "金额与中标一致"})
    check("I5-3e 审批同意 200", r.status_code == 200, r.text[:100])
    contract = next((x for x in c.get(f"{BASE}/contracts", headers=H).json()["data"] if x["id"] == contract_id), None)
    check("I5-3f 审批通过 → lifecycle 0→1 + check_status=2",
          contract and contract["lifecycle_status"] == 1 and contract["check_status"] == 2, str(contract)[:120])

    # ===== 回款审批与核销 =====
    r = c.post(f"{BASE}/receivables", headers=H, json={"contract_id": int(contract_id), "money": 200000})
    check("I5-4 回款登记 201", r.status_code == 201, r.text[:100])
    recv_id = r.json()["data"]["id"]
    c.post(f"{BASE}/receivables/{recv_id}/submit", headers=H)
    todo2 = c.get(f"{BASE}/approvals/todo", headers=H).json()["data"]
    r = c.post(f"{BASE}/approvals/{todo2[0]['instance_id']}/decide", headers=H,
               json={"decision": "approve", "comment": "到账核实"})
    check("I5-4b 回款审批同意", r.status_code == 200, r.text[:100])
    contract = next((x for x in c.get(f"{BASE}/contracts", headers=H).json()["data"] if x["id"] == contract_id), None)
    check("I5-4c 回款核销（received_money=200000 + lifecycle 1→2 执行中）",
          contract and contract["received_money"] == 200000 and contract["lifecycle_status"] == 2, str(contract)[:120])

    # ===== 发票登记（P17）=====
    r = c.post(f"{BASE}/invoices", headers=H, json={"contract_id": int(contract_id), "money": 100000,
                                                    "title": f"I5客户{TS}有限公司", "tax_number": "91330100MA27X8TT0X"})
    check("I5-5 发票登记 201", r.status_code == 201, r.text[:100])

    # ===== Plan 单轨（ADR-019）：copilot 写意图 → ai_plan → 他人确认执行 =====
    c.post(f"{BASE}/flags/set", headers=H, json={"flag_key": "ff_tools", "enabled": True})
    r = c.post(f"{BASE}/ai/copilot", headers=H, json={"text": "给客户建个任务：提交I5合同资料，截止2026-12-05"})
    body = r.json().get("data", {})
    action = next((a for a in body.get("actions", []) if a.get("ledger") == "ai_plan"), None)
    check("I5-6 copilot 写意图产 ai_plan（ledger=ai_plan，非 ai_action 卡）", action is not None, str(body)[:140])
    plan_id = action["action_id"] if action else None
    if plan_id:
        plans = c.get(f"{BASE}/ai/gov/plans", headers=H).json()["data"]["plans"]
        mine = next((p for p in plans if p["id"] == plan_id), None)
        check("I5-6b Plan 账本 pending（expires_at 24h 窗口）", mine and mine["status"] == "pending", str(mine)[:120])
        # 低风险写（record.create）按 2026-11-28 裁决允许委托人本人验收；高风险才双签。
        r = accept_plan(c, plan_id, H)
        self_confirmed = r.status_code == 200 and (r.json().get("data") or {}).get("status") == "executed"
        check("I5-6c 低风险计划本人确认 → executed（maker-checker 豁免面）" if self_confirmed
              else "I5-6c 发起人自确认 422（confirmed_by ≠ proposed_by）",
              self_confirmed or r.status_code == 422, f"{r.status_code} {r.text[:100]}")
        # 他人确认 → 执行 → 任务落库（已本人执行时验证终态不可复活）
        c.post(f"{BASE}/org/members", headers=H, json={"email": REP_EMAIL, "realname": "确认人乙", "password": PASSWORD, "role_codes": ["sales_rep"]})
        tok_rep = c.post(f"{BASE}/auth/login", json={"email": REP_EMAIL, "password": PASSWORD}).json()["data"]["access_token"]
        r = accept_plan(c, plan_id, hdr(tok_rep, tid))
        if self_confirmed:
            check("I5-6d 已执行 Plan 再确认 422（终态不可复活）", r.status_code == 422,
                  f"{r.status_code} {r.text[:120]}")
        else:
            ok = r.status_code == 200 and r.json()["data"]["status"] == "executed"
            check("I5-6d 他人确认 → executed（执行前重判通过）", ok, f"{r.status_code} {r.text[:120]}")
        tasks = c.get(f"{BASE}/tasks?page_size=50", headers=H).json()["data"]
        check("I5-6e Plan 执行任务真实落库", any("I5合同资料" in (t.get("title") or "") for t in tasks), f"n={len(tasks)}")

    # ===== auto_applied + 撤销（G2-3/G2-4）：塞满 observe 窗口 → 开 AUTO_WRITE → 自动执行 → 撤销 =====
    sql(f"INSERT INTO ai_observed_action (id, tenant_id, agent_id, op, intended_effect, gmt_create_time) "
        f"SELECT 900000000000000000 + g, {tid}, 'm0_copilot', 'task.create', 'CONFIRM_WRITE', "
        f"now() - interval '8 days' FROM generate_series(1, 210) g")
    r = c.post(f"{BASE}/flags/set", headers=H, json={"flag_key": "ff_auto_write", "enabled": True})
    check("I5-7 observe 跑满（≥200 次）→ 开 AUTO_WRITE 200", r.status_code == 200, f"{r.status_code} {r.text[:100]}")
    r = c.post(f"{BASE}/ai/copilot", headers=H, json={"text": "建个任务：周五前准备I5演示材料，截止2026-12-04"})
    body = r.json().get("data", {})
    auto = next((a for a in body.get("actions", []) if a.get("status") == "auto_applied"), None)
    # A-08：pilot_tenants 只含演示租户；本套件临时租户即使 ff_auto_write 开也必须回落人确认。
    check("I5-7b 非试点租户不自动执行（A-08 fail-closed：仍走人确认）",
          auto is None and bool(body.get("actions")), str(body)[:160])
    if auto:
        tasks = c.get(f"{BASE}/tasks?page_size=50", headers=H).json()["data"]
        ok = any("I5演示材料" in (t.get("title") or "") for t in tasks)
        check("I5-7c 自动执行任务真实落库", ok, f"n={len(tasks)}")
        r = c.post(f"{BASE}/ai/gov/actions/{auto['action_id']}/undo", headers=H, json={"confirm": True})
        check("I5-7d 撤销 200（72h 窗口内）", r.status_code == 200, f"{r.status_code} {r.text[:100]}")
        tasks = c.get(f"{BASE}/tasks?page_size=50", headers=H).json()["data"]
        check("I5-7e 撤销回滚（任务软删不可见）", not any("I5演示材料" in (t.get("title") or "") for t in tasks), f"n={len(tasks)}")
        r = c.post(f"{BASE}/ai/gov/actions/{auto['action_id']}/undo", headers=H, json={"confirm": True})
        check("I5-7f 重复撤销 422（仅 auto_applied 可撤）", r.status_code == 422, f"{r.status_code} {r.text[:80]}")
    r = c.get(f"{BASE}/ai/gov/overview", headers=H).json()["data"]
    check("I5-7g 治理台统计（非试点 auto_executed=0 + G2-5 阈值 0.15）",
          r.get("auto_executed", 0) == 0 and r.get("g2_5_threshold") == 0.15, str(r)[:120])
    sql(f"DELETE FROM ai_observed_action WHERE tenant_id = {tid}")
    c.post(f"{BASE}/flags/set", headers=H, json={"flag_key": "ff_auto_write", "enabled": False})

    # ===== P06 导入向导 =====
    csv_body = "项目名称,联系人,手机,招标编号,金额\n导入测试项目A,张三,13900001111,IMP-001,300万\n导入测试项目B,李四,,IMP-002,\n导入测试项目A重复,王五,,IMP-001,\n"
    r = c.post(f"{BASE}/leads/import/preview", headers=H, files={"file": ("leads.csv", csv_body.encode(), "text/csv")})
    ok = r.status_code == 200
    data = r.json()["data"] if ok else {}
    dup_rows = [x for x in data.get("rows", []) if x.get("duplicate")] if ok else []
    check("I5-8 导入预览（解析 + 招标编号查重命中 1 行）", ok and data.get("total") == 3 and len(dup_rows) == 1,
          f"total={data.get('total')} dup={len(dup_rows)}")
    rows = [x for x in data.get("rows", []) if not x.get("duplicate")] if ok else []
    r = c.post(f"{BASE}/leads/import/confirm", headers=H, json={"rows": rows})
    check("I5-8b 确认导入（新建 2 条非重复行）", r.status_code == 201 and r.json()["data"]["created"] == 2, r.text[:120])
    leads = c.get(f"{BASE}/leads?page_size=50", headers=H).json()["data"]
    check("I5-8c 导入线索真实落库", sum(1 for l in leads if "导入测试项目" in (l.get("project_name") or "")) >= 2, f"n={len(leads)}")

    GOV_EMAIL = f"i5_gov_{TS}@e2e.cn"  # 治理确认人独立账号（tenant_admin，≠发起人）
    # ===== overlay 六键（G2-2）：发起 → 单管理员冷却自审被拒 =====
    r = c.post(f"{BASE}/ai/gov/overlays", headers=H, json={
        "agent_id": "m0_copilot", "skill": None,
        "overlay": {"max_effect": "READ", "autonomy": "L0"}, "note": "收窄到只读"})
    ok = r.status_code == 201
    check("I5-9 overlay 发起 201（六键白名单）", ok, f"{r.status_code} {r.text[:100]}")
    ov_id = r.json()["data"]["overlay_id"] if ok else None
    r = c.post(f"{BASE}/ai/gov/overlays/{ov_id}/confirm", headers=H, json={"decision": "confirm"})
    ok = r.status_code == 422 and ("冷却" in r.text or "maker" in r.text or "24h" in r.text)
    check("I5-9b 单管理员 24h 冷却内自确认被拒（〔R46〕/公示简化版）", ok, f"{r.status_code} {r.text[:120]}")
    r = c.post(f"{BASE}/ai/gov/overlays", headers=H, json={
        "agent_id": "m0_copilot", "skill": None, "overlay": {"suggest": True}})
    check("I5-9c overlay 未知键拒（fail-closed 六键白名单）", r.status_code == 422, f"{r.status_code} {r.text[:100]}")
    # 第二管理员（≠发起人，独立账号）确认 → effective
    c.post(f"{BASE}/org/members", headers=H, json={"email": GOV_EMAIL, "realname": "治理确认人", "password": PASSWORD, "role_codes": ["tenant_admin"]})
    tok_gov = c.post(f"{BASE}/auth/login", json={"email": GOV_EMAIL, "password": PASSWORD}).json()["data"]["access_token"]
    r = c.post(f"{BASE}/ai/gov/overlays/{ov_id}/confirm", headers=hdr(tok_gov, tid), json={"decision": "confirm"})
    check("I5-9c2 第二管理员确认 → effective（〔R46〕maker-checker）",
          r.status_code == 200 and r.json()["data"]["state"] == "effective", f"{r.status_code} {r.text[:100]}")
    r = c.post(f"{BASE}/ai/gov/overlays", headers=H, json={
        "agent_id": "m0_copilot", "skill": None, "overlay": {"autonomy": "L1"}})
    check("I5-9d overlay 只降不升（L0→L1 被拒）", r.status_code in (403, 422), f"{r.status_code} {r.text[:100]}")

    # ===== GATE-2 G2-2 机检（配置 autonomy=L1 前校验 observe 窗口——被拒并留痕） =====
    sql(f"DELETE FROM ai_agent_overlay WHERE tenant_id = {tid}")  # 清掉 L0 生效值，构造「无 current」提案
    r = c.post(f"{BASE}/ai/gov/overlays", headers=H, json={
        "agent_id": "m0_copilot", "skill": None, "overlay": {"autonomy": "L1"}, "note": "G2-2 机检用例"})
    ok = r.status_code == 201
    ov_l1 = r.json()["data"]["overlay_id"] if ok else None
    check("I5-9e L1 overlay 提案 201（提案不拦，配置=确认时拦）", ok, f"{r.status_code} {r.text[:100]}")
    r = c.post(f"{BASE}/ai/gov/overlays/{ov_l1}/confirm", headers=hdr(tok_gov, tid), json={"decision": "confirm"})
    check("I5-9f 确认 L1 被 GATE-2 拒（observe 窗口未跑满 403）",
          r.status_code == 403 and "GATE2.NOT_SATISFIED" in r.text, f"{r.status_code} {r.text[:140]}")
    r = c.get(f"{BASE}/audit/logs?category=AI&page_size=10", headers=H).json()
    check("I5-9g gate2.reject 留痕审计落库（overlay 配 L1 路径）",
          any(a.get("action") == "gate2.reject" for a in r.get("data", [])), str(r)[:120])
    sql(f"DELETE FROM ai_agent_overlay WHERE tenant_id = {tid}")


    fails = [x for x in results if not x[1]]
    print(f"\n===== I5 E2E：{len(results) - len(fails)}/{len(results)} 通过 =====")
    for name, _, detail in fails:
        print(f"  [FAIL] {name} —— {detail}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
