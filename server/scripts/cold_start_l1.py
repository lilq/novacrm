"""L1 开闸冷启动驱动（设计 v2.2 §9.1 四步的真实流量执行，2026-11-27 拍板执行）。

四步：
  ① observe 影子累计：真实调 copilot 写意图 ×N（observe_shadow 默认开——零副作用留痕）
  ② G2-1 判定：≥200 次（observe_window_satisfied）
  ③ 开 ff_auto_write（flags 层机检放行）+ 驱动 task.create 自动执行 → ai_action auto_applied
  ④ 撤销其中一小部分 → undone → 撤销率出数（G2-5 门禁 ≤15%）

全部走真实 API（httpx → nginx），不用任何 DB 直写——observe/记账/审计链同生产。
用法：server/.venv/bin/python scripts/cold_start_l1.py [--observe 210] [--auto 20] [--undo-rate 0.1]
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

import httpx

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))  # DB 统计段需要 infra（API 流量段不需要）
BASE = os.environ.get("NOVA_BASE", "http://127.0.0.1/api/v1")
TENANT = os.environ.get("NOVA_PILOT_TENANT", "399428938440380416")
EMAIL, PASSWORD = "demo@nova.cn", "Demo1234"


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--observe", type=int, default=210, help="observe 影子目标次数（≥200 达 G2-1）")
    ap.add_argument("--auto", type=int, default=20, help="AUTO_WRITE 自动执行条数（撤销率分母）")
    ap.add_argument("--undo-rate", type=float, default=0.10, help="撤销比例（G2-5 门禁 ≤0.15）")
    args = ap.parse_args()

    async with httpx.AsyncClient(base_url=BASE, timeout=90, trust_env=False) as c:
        r = await c.post("/auth/login", json={"email": EMAIL, "password": PASSWORD})
        token = r.json()["data"]["access_token"]
        h = {"Authorization": f"Bearer {token}", "X-Tenant-Id": TENANT}

        # ── ①② observe 影子累计（轻并发；每次真实 LLM 意图路由 + 判定链留痕）──
        ov = (await c.get("/ai/gov/observe", headers=h)).json()
        cur = sum(int(row.get("count") or 0) for row in (ov.get("data") or []))
        print(f"[observe] 当前累计 {cur} 次，目标 {args.observe}")
        need = max(0, args.observe - cur)
        if need:
            t0 = time.perf_counter()
            sem = asyncio.Semaphore(4)
            ok = fail = 0

            async def one(i: int) -> None:
                nonlocal ok, fail
                async with sem:
                    try:
                        r = await c.post("/ai/copilot", headers=h, json={
                            "text": f"冷启动留痕{i}：给演示客户建一个跟进任务，标题为「观察窗口第{i}条」，"
                                    f"截止时间2026-12-0{1 + i % 9}"})
                        ok += 1 if r.status_code in (200, 201) else 0
                        fail += 0 if r.status_code in (200, 201) else 1
                    except Exception:
                        fail += 1

            await asyncio.gather(*(one(i) for i in range(need)))
            print(f"[observe] 发起 {need} 次成功 {ok} 失败 {fail}（{time.perf_counter() - t0:.0f}s）")
        ov = (await c.get("/ai/gov/observe", headers=h)).json()
        rows = ov.get("data") or []
        total = sum(int(row.get("count") or 0) for row in rows)
        print(f"[observe] 现累计 {total} 次 → G2-1 satisfied={any(row.get('satisfied') for row in rows)}")
        if not any(row.get("satisfied") for row in rows):
            print("G2-1 未达成——停止开闸（fail-closed，不硬闯）")
            return 1

        # ── ③ 开 ff_auto_write（flags 层机检应放行）──
        r = await c.post("/flags/set", headers=h,
                         json={"flag_key": "ff_auto_write", "enabled": True, "scope": "tenant"})
        if r.status_code != 200:
            print(f"[auto_write] 开启被拒（预期内的 G2 机检？）：{r.status_code} {r.text[:160]}")
            return 1
        print("[auto_write] ff_auto_write=on（G2-1 窗口已达成，机检放行）")

        # ── ③ 自动执行（G2-4 白名单 op：task.create）→ ai_action auto_applied ──
        t0 = time.perf_counter()
        applied: list[str] = []
        sem = asyncio.Semaphore(3)

        async def auto_one(i: int) -> None:
            async with sem:
                r = await c.post("/ai/copilot", headers=h, json={
                    "text": f"给演示客户建任务：自动执行验证第{i}条——提交幕墙方案清单，截止2026-12-1{i % 10}"})
                try:
                    for a in ((r.json().get("data") or {}).get("actions") or []):
                        if a.get("status") == "auto_applied" or a.get("ledger") == "auto":
                            applied.append(a.get("action_id") or "")
                        elif a.get("action_id") and (r.json().get("data") or {}).get("auto_applied"):
                            applied.append(a["action_id"])
                except Exception:  # noqa: S110
                    pass

        await asyncio.gather(*(auto_one(i) for i in range(args.auto)))
        print(f"[auto] 发起 {args.auto} 条 → auto_applied {len(applied)} 条（{time.perf_counter() - t0:.0f}s）")

        # 以 ai_action 实际行数为准（auto_applied 计数）
        from sqlalchemy import text

        from infra.db import get_session_factory, dispose_engine

        factory = get_session_factory()
        async with factory() as session:
            from infra.db import bind_tenant

            await bind_tenant(session, int(TENANT))
            row = (await session.execute(text(
                "SELECT count(*) FILTER (WHERE status='auto_applied') AS a, "
                "count(*) FILTER (WHERE status='undone') AS u FROM ai_action "
                "WHERE tenant_id=:t AND deleted_at IS NULL "
                "AND gmt_create_time >= now() - interval '30 days'"), {"t": int(TENANT)})).mappings().first()
        applied_n, undone_n = int(row["a"]), int(row["u"])
        await dispose_engine()
        if applied_n == 0:
            print("[auto] 无 auto_applied 行——检查 overlay/白名单/pilot 配置")
            return 1

        # ── ④ 撤销一小部分（G2-5 出数：undone/auto_applied ≤15%）──
        undo_n = max(1, int(applied_n * args.undo_rate))
        r = await c.get("/ai/gov/plans", headers=h)
        actions = ((r.json().get("data") or {}).get("auto_actions") or [])
        undoable = [a["id"] for a in actions if a.get("status") == "auto_applied"][:undo_n]
        done = 0
        for aid in undoable:
            r = await c.post(f"/ai/gov/actions/{aid}/undo", headers=h, json={"confirm": True})
            done += 1 if r.status_code == 200 else 0
        undone_n += done
        rate = undone_n / applied_n if applied_n else None
        print(f"[undo] 撤销 {done}/{len(undoable)} → 30 天窗口 undone={undone_n} applied={applied_n} "
              f"undo_rate={rate and round(rate, 3)}（门禁 ≤0.15）")
        if rate is None or rate > 0.15:
            print("G2-5 撤销率超门禁——如实登记（开闸应回滚）")
            return 1
        print("== 冷启动完成：G2-1 satisfied / ff_auto_write on / 撤销率出数且达标 ==")
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
