"""NovaCRM E2E 接口测试（针对已交付 I0/I1 功能 + 已发现问题验证）。

运行：server venv 下 python /tmp/novacrm-e2e/e2e_test.py
目标：http://localhost/api/v1（nginx）
"""
from __future__ import annotations

import json
import sys
import time

import httpx

from e2e_common import RetryingClient

BASE = "http://localhost/api/v1"
TS = str(int(time.time()))[-6:]
ADMIN_EMAIL = f"qa_admin_{TS}@e2e.cn"
REP_EMAIL = f"qa_rep_{TS}@e2e.cn"
PASSWORD = "QaPass1234"

results: list[tuple[str, str, str]] = []  # (name, PASS/FAIL, detail)


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, "PASS" if ok else "FAIL", detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""))


def hdr(tok: str, tid: str) -> dict:
    return {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tid}


def main() -> int:
    c = RetryingClient(timeout=30)

    # ---------- A 注册 / 登录 ----------
    r = c.post(f"{BASE}/auth/register", json={
        "tenant_name": f"E2E测试租户{TS}", "admin_email": ADMIN_EMAIL,
        "admin_password": PASSWORD, "admin_name": "QA管理员",
    })
    check("A1 自助注册", r.status_code == 201, r.text[:200])
    tenant_id = r.json()["data"]["tenant_id"]

    r = c.post(f"{BASE}/auth/login", json={"email": ADMIN_EMAIL, "password": PASSWORD})
    check("A2 登录", r.status_code == 200 and r.json()["data"].get("access_token"), r.text[:200])
    tok = r.json()["data"]["access_token"]

    # 错误密码
    r = c.post(f"{BASE}/auth/login", json={"email": ADMIN_EMAIL, "password": "WrongPass1"})
    check("A3 错误密码 401", r.status_code == 401, r.text[:120])

    # 缺租户头
    r = c.get(f"{BASE}/leads", headers={"Authorization": f"Bearer {tok}"})
    check("A4 缺 X-Tenant-Id 400 TENANT.REQUIRED", r.status_code == 400 and "TENANT.REQUIRED" in r.text, r.text[:120])

    # ---------- B 线索 ----------
    r = c.post(f"{BASE}/leads", headers=hdr(tok, tenant_id), json={
        "project_name": "E2E市政道路项目", "contact_name": "张三",
        "contact_mobile": "13812345678", "intent_amount": 8000000,
    })
    check("B1 建线索", r.status_code == 201, r.text[:200])
    lead = r.json()["data"]
    check("B2 手机号掩码 138****5678", lead.get("contact_mobile_mask") == "138****5678", str(lead.get("contact_mobile_mask")))

    r = c.get(f"{BASE}/leads/{lead['id']}", headers=hdr(tok, tenant_id))
    check("B3 线索详情", r.status_code == 200 and r.json()["data"]["project_name"] == "E2E市政道路项目")

    # C 状态机旁路：手动 status=3（应拒绝——立项只能走 /establish）
    r = c.post(f"{BASE}/leads/{lead['id']}/status", headers=hdr(tok, tenant_id), json={"status": 3})
    check("C1 手动置 status=3 被拒（立项必须走事务）", r.status_code == 422,
          f"当前返回 {r.status_code}: {r.text[:120]}")

    # D 立项事务（C1 若失败则本线索已脏，改用新线索验证立项）
    lead2 = c.post(f"{BASE}/leads", headers=hdr(tok, tenant_id), json={
        "project_name": "E2E桥梁加固项目", "contact_name": "李四", "contact_mobile": "13987654321",
    }).json()["data"]
    r = c.post(f"{BASE}/leads/{lead2['id']}/establish", headers=hdr(tok, tenant_id), json={"customer_name": "E2E城建集团"})
    check("D1 立项成功", r.status_code in (200, 201), r.text[:200])
    est = r.json().get("data") or {"customer": {"id": 0}, "opportunity": {"id": 0}}
    customer_id, opp_id = est["customer"]["id"], est["opportunity"]["id"]

    # 重复立项应 422（对刚立项的 lead2 重复发起）
    r = c.post(f"{BASE}/leads/{lead2['id']}/establish", headers=hdr(tok, tenant_id), json={})
    check("D2 重复立项 422", r.status_code == 422, r.text[:120])

    # 同名客户查重（直连建档）
    r = c.post(f"{BASE}/customers", headers=hdr(tok, tenant_id), json={"customer_name": "E2E城建集团"})
    check("D3 同名客户查重 422", r.status_code == 422, r.text[:120])

    # E 跟进 + 任务
    r = c.post(f"{BASE}/activities", headers=hdr(tok, tenant_id), json={
        "activity_type": 1, "activity_type_id": lead["id"], "content": "E2E首次拜访，意向明确",
    })
    check("E1 线索跟进 201", r.status_code == 201, r.text[:200])
    r = c.get(f"{BASE}/leads/{lead['id']}", headers=hdr(tok, tenant_id))
    check("E2 首次跟进状态 0→1", r.json()["data"]["status"] == 1, str(r.json()["data"]["status"]))

    r = c.post(f"{BASE}/tasks", headers=hdr(tok, tenant_id), json={
        "title": "E2E准备方案文档", "deadline": "2020-01-01T00:00:00Z",  # 过期→规则应标逾期
    })
    check("E3 建任务 201", r.status_code == 201, r.text[:200])
    task_id = r.json()["data"]["id"]

    # F 拜访：客户+商机同时关联，打卡后时间线落点应为商机维度可查（或至少一致）
    r = c.post(f"{BASE}/visits", headers=hdr(tok, tenant_id), json={
        "customer_id": customer_id, "opp_id": opp_id, "plan_time": "2026-11-25T10:00:00",
        "purpose": "E2E现场勘察",
    })
    check("F1 建拜访计划 201", r.status_code == 201, r.text[:200])
    visit_id = r.json()["data"]["id"]
    r = c.post(f"{BASE}/visits/{visit_id}/signin", headers=hdr(tok, tenant_id), json={
        "sign_lat": 31.2304, "sign_lng": 121.4737, "record_content": "E2E勘察完成", "location_text": "上海市区",
    })
    check("F2 签到成功", r.status_code in (200, 201), r.text[:200])
    # 时间线归属：关联商机时，商机与客户两条时间线都应有拜访记录
    opp_tl = c.get(f"{BASE}/opportunities/{opp_id}", headers=hdr(tok, tenant_id)).json()["data"].get("timeline", [])
    check("F2b 商机时间线含拜访记录", any(a.get("category") == "visit" for a in opp_tl), str(len(opp_tl)))
    r = c.post(f"{BASE}/visits/{visit_id}/signin", headers=hdr(tok, tenant_id), json={
        "sign_lat": 31.2304, "sign_lng": 121.4737,
    })
    check("F3 重复打卡 422", r.status_code == 422, r.text[:120])

    # G 逾期规则手动触发（worker 任务队列不可达，直接容器内跑引擎）
    import subprocess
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
    rules_json = None
    try:
        rules_json = json.loads(out.stdout.strip().splitlines()[-1]) if out.stdout.strip() else None
    except Exception:
        pass
    check("G1 规则引擎全绿", bool(rules_json) and all(x["ok"] for x in rules_json),
          f"{out.stdout[:200]}{out.stderr[:200]}")
    overdue_ok = bool(rules_json) and any(x["r"] == "task_overdue" and x["n"] >= 1 for x in rules_json)
    check("G2 逾期任务被标记（affected≥1）", overdue_ok, str(rules_json))

    # H kill switch → AI 入口必须 KILL.RUNNING（而非 500）
    r = c.post(f"{BASE}/flags/set", headers=hdr(tok, tenant_id), json={"flag_key": "ff_kill_switch", "enabled": True})
    check("H1 开启全局止血", r.status_code == 200, r.text[:120])
    r = c.post(f"{BASE}/ai/capture", headers=hdr(tok, tenant_id), json={
        "raw_text": "今天拜访了城建集团王总，讨论了市政道路项目的数字化需求，下一步提供方案。",
    })
    check("H2 止血生效 → KILL.RUNNING（非 500）",
          r.status_code in (429, 503) and "KILL.RUNNING" in r.text,
          f"当前 {r.status_code}: {r.text[:160]}")
    # 业务读写不受影响（PRD 原则 12）
    r = c.get(f"{BASE}/leads", headers=hdr(tok, tenant_id))
    check("H3 止血期间业务读写不受影响", r.status_code == 200, r.text[:120])
    r = c.post(f"{BASE}/flags/set", headers=hdr(tok, tenant_id), json={"flag_key": "ff_kill_switch", "enabled": False})
    check("H4 关闭止血", r.status_code == 200)

    # I LLM 离线时错误应可解释（503 LLM.UNAVAILABLE，非裸 500）。
    # 环境条件化：开发机 llama-server 在线时 capture 会成功 201——改为验证
    # 「在线 → 正常提案 201 / 离线 → 503 可解释」两个分支都不得是裸 500。
    r = c.post(f"{BASE}/ai/capture", headers=hdr(tok, tenant_id), json={
        "raw_text": "今天拜访了城建集团王总，讨论了市政道路项目的数字化需求，下一步提供方案。",
    })
    if r.status_code == 201:
        check("I1 LLM 在线 → capture 正常提案（201，提案制不出直写）",
              r.json().get("data", {}).get("status") in ("proposed", "replayed"), r.text[:120])
    else:
        check("I1 LLM 离线 → 可解释错误（503 LLM.UNAVAILABLE，非裸 500）",
              r.status_code == 503 and "LLM" in r.text,
              f"当前 {r.status_code}: {r.text[:160]}")

    # J 数据范围（IDOR 家族）：data_scope=1 成员详情越权
    # 新建成员（销售代表，data_scope=1）
    r = c.post(f"{BASE}/org/members", headers=hdr(tok, tenant_id), json={
        "email": REP_EMAIL, "realname": "QA销售", "password": PASSWORD, "role_codes": ["sales_rep"],
    })
    check("J1 新增成员 201", r.status_code == 201, r.text[:200])
    r = c.post(f"{BASE}/auth/login", json={"email": REP_EMAIL, "password": PASSWORD})
    rep_tok = r.json()["data"]["access_token"]
    # admin 名下线索：rep 列表看不到
    r = c.get(f"{BASE}/leads", headers=hdr(rep_tok, tenant_id))
    ids = [x["id"] for x in r.json()["data"]]
    check("J2 rep 列表不含他人线索（scope=本人）", lead["id"] not in ids, f"{len(ids)} 条")
    # 但详情可直取（越权读）
    r = c.get(f"{BASE}/leads/{lead['id']}", headers=hdr(rep_tok, tenant_id))
    check("J3 rep 详情不可越权读（404/403）", r.status_code in (403, 404),
          f"当前 {r.status_code} —— 详情接口未做数据范围判定")

    # K next_time 传字符串 → 当前 500
    r = c.post(f"{BASE}/activities", headers=hdr(tok, tenant_id), json={
        "activity_type": 1, "activity_type_id": lead["id"], "content": "带下次时间",
        "next_time": "2026-12-01T10:00:00",
    })
    check("K1 next_time ISO 字符串被正确解析（非 500）", r.status_code == 201,
          f"当前 {r.status_code}: {r.text[:160]}")

    # L WS 建连
    try:
        import websockets

        async def ws_probe():
            uri = f"ws://localhost/ws?token={tok}&X-Tenant-Id={tenant_id}"
            async with websockets.connect(uri, open_timeout=5) as ws:
                return "connected"

        import asyncio
        ws_status = asyncio.run(ws_probe())
        check("L1 WS 建连 <2s", ws_status == "connected")
    except Exception as exc:
        check("L1 WS 建连", False, f"{type(exc).__name__}: {exc}")

    # 汇总
    fails = [r for r in results if r[1] == "FAIL"]
    print(f"\n===== E2E 汇总：{len(results) - len(fails)}/{len(results)} 通过，{len(fails)} 失败 =====")
    for name, st, detail in fails:
        print(f"  [FAIL] {name} —— {detail}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
