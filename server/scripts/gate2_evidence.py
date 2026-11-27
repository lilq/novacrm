"""D-04 L1 逐 skill 扩面——GATE-2 五条证据清单输出（核验工具，非开闸器）。

逐 (tenant, agent, skill) 输出：observe 窗口进度、白名单登记、auto_write 预设、
机检状态、撤销率——**证据不足即不开**（设计明令：一次性全开禁令；未跑满窗口的
档位开启在 flags 层被 403 GATE2.NOT_SATISFIED 拒并留痕）。

P2-01（2026-11-27 核查）：G2-3/G2-4/G2-5 此前是硬编码文案——「只要脚本能跑就输出机检 PASS」
不可审计。本版全部实时计算：
  G2-1 observe 窗口改为「近 7 天每天都有 observe 记录 或 7 天窗口内 ≥200 次」（口径收紧）
  G2-3 实际执行 check_contracts 与 gate_e2e_test，捕获返回码
  G2-4 读取 var/nightly_golden_*.txt 最新报告并解析通过/失败数
  G2-5 从 ai_action 计算 undone/auto_applied；分母 0 → 明确「未出数」不输出结论性 PASS
输出 JSON（var/gate2_evidence.json）+ 文本（var/gate2_evidence.txt）双份；任一项无法计算 → 退出码非 0。
"""
import asyncio
import json
import re
import os
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

import yaml

REPO = SERVER.parent


def _run_gate(check_script: Path, args: list[str] | None = None, env: dict | None = None) -> tuple[int, str]:
    """实跑一个门禁脚本并捕获返回码与尾部输出（G2-3 证据 = 真实返回码，非文案）。"""
    import os

    cmd = [sys.executable, str(check_script), *(args or [])]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=300,
                           cwd=str(SERVER), env={**os.environ, **(env or {})})
        return p.returncode, (p.stdout or p.stderr).strip().splitlines()[-1][:160] if (p.stdout or p.stderr) else ""
    except Exception as exc:
        return 1, f"执行异常: {exc}"


def _nightly_report() -> dict:
    """G2-4：读取最新 nightly golden 报告（var/nightly_golden_*.txt），解析通过/失败。"""
    var_dir = SERVER / "var"
    reports = sorted(var_dir.glob("nightly_golden_*.txt"), key=lambda p: p.stat().st_mtime) if var_dir.exists() else []
    if not reports:
        return {"ok": False, "reason": "无 var/nightly_golden_*.txt 报告（observe 窗口未达成或 nightly 未跑）"}
    latest = reports[-1]
    text_body = latest.read_text(encoding="utf-8", errors="replace")
    passed = sum(1 for line in text_body.splitlines() if "PASS" in line or "✓" in line)
    failed = sum(1 for line in text_body.splitlines() if "FAIL" in line or "✗" in line)
    # golden 报告口径（eval_capture 输出形如「字段抽取准确率: 0.97（57/59）…验收线: ≥0.8」）：
    # 解析实测值与验收线比较——无 PASS/FAIL 行的确定性报告按此判，避免 passed=0 误报「无证据」
    acc_ok = None
    m = re.search(r"准确率:\s*([0-9.]+).*?验收线:\s*≥\s*([0-9.]+)", text_body)
    if m:
        acc_ok = float(m.group(1)) >= float(m.group(2))
    if acc_ok is not None:
        return {"ok": acc_ok, "file": latest.name, "golden_acc": float(m.group(1)),
                "threshold": float(m.group(2)),
                "passed_lines": passed, "failed_lines": failed,
                "reason": "" if acc_ok else f"golden 准确率 {m.group(1)} < 验收线 {m.group(2)}"}
    return {"ok": failed == 0 and passed > 0, "file": latest.name,
            "passed_lines": passed, "failed_lines": failed,
            "reason": "" if failed == 0 else f"报告含 {failed} 条失败行"}


async def main() -> int:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from infra.config import get_settings

    # 跨租户证据聚合走 owner 通道（app 角色受 RLS 限制——无租户上下文只见系统可见行，
    # 会把演示/E2E 之外租户的 observe/undo 数据全部误报为 0；诊断工具与 doctor 同口径）
    s = get_settings()
    url = os.environ.get("NOVA_MIGRATION_URL") or (s.migration_url or None) or s.database_url
    # auto_write.yaml 白名单（G2-2 登记 + G2-5 试点范围都依赖——先加载）
    aw_path = SERVER / "ai" / "config" / "auto_write.yaml"
    aw = (yaml.safe_load(aw_path.read_text(encoding="utf-8")) or {}) if aw_path.exists() else {}
    engine = create_async_engine(url, pool_pre_ping=True)
    lines = ["== D-04 GATE-2 五条证据清单（逐 (tenant, agent, skill)）=="]
    g2_1_rows = []
    async with engine.connect() as conn:
        tenant_rows = (await conn.execute(text(
            "SELECT id FROM sys_tenant WHERE status != 4"))).scalars().all()
        for tid in (tenant_ids := tenant_rows):
            # owner 连接不受 RLS 限制——无需 set_config（保留行以说明口径变化）
            n = (await conn.execute(text(
                "SELECT count(*) FROM ai_observed_action WHERE tenant_id = :t"), {"t": tid})).scalar()
            days = (await conn.execute(text(
                "SELECT COALESCE(date_part('day', now() - min(gmt_create_time)), 0) "
                "FROM ai_observed_action WHERE tenant_id = :t"), {"t": tid})).scalar()
            # G2-1 口径收紧（P2-01）：近 7 天每天都有 observe 记录，或 7 天窗口内 ≥200 次
            days_7 = (await conn.execute(text(
                "SELECT count(DISTINCT date(gmt_create_time)) FROM ai_observed_action "
                "WHERE tenant_id = :t AND gmt_create_time >= now() - interval '7 days'"), {"t": tid})).scalar()
            recent_7 = (await conn.execute(text(
                "SELECT count(*) FROM ai_observed_action WHERE tenant_id = :t "
                "AND gmt_create_time >= now() - interval '7 days'"), {"t": tid})).scalar()
            satisfied = (int(days_7 or 0) >= 7) or (int(recent_7 or 0) >= 200)
            g2_1_rows.append({"tenant": str(tid), "observe_total": int(n or 0),
                              "span_days": round(float(days or 0)), "active_days_7d": int(days_7 or 0),
                              "count_7d": int(recent_7 or 0), "satisfied": satisfied})
            lines.append(f"tenant {tid}: observe {n} 次 / 跨 {days:.0f} 天（近7天活跃 {days_7} 天 / {recent_7} 次）"
                         f"→ G2-1 satisfied={satisfied}"
                         f"（未达成时开 ff_auto_write = 403 GATE2.NOT_SATISFIED 并留痕——实测）")

        # G2-5 撤销率（ai_action 实算；**限定试点租户**——撤销率门禁是试点租户的质量承诺，
        # 全库聚合会被 gate-e2e 的撤销测试数据污染（E2E 租户 undo 行不计入业务口径））
        pilots = [str(x) for x in (aw.get("pilot_tenants") or [])] if aw else []
        if pilots:
            g2_5_row = (await conn.execute(text(
                "SELECT count(*) FILTER (WHERE status = 'auto_applied') AS applied, "
                "count(*) FILTER (WHERE status = 'undone') AS undone "
                "FROM ai_action WHERE deleted_at IS NULL "
                "AND tenant_id = ANY(:pilots) "
                "AND gmt_create_time >= now() - interval '30 days'"),
                {"pilots": [int(x) for x in pilots]})).mappings().first()  # psycopg 适配 list[int] → bigint[]
        else:
            g2_5_row = {"applied": 0, "undone": 0}
    applied_n, undone_n = int(g2_5_row["applied"] or 0), int(g2_5_row["undone"] or 0)
    total_n = applied_n + undone_n
    g2_5 = {"applied": applied_n, "undone": undone_n, "sample": total_n,
            "rate": round(undone_n / total_n, 4) if total_n else None,
            "threshold": 0.15,
            "satisfied": (undone_n / total_n <= 0.15) if total_n else None,
            "reason": "" if total_n else "分母=0（无 AUTO_WRITE 执行样本）——未出数，不输出 PASS"}

    # G2-2 白名单登记（fail-closed：文件缺失/清空 = 全人工确认）
    aw_ops = aw.get("ops") or aw.get("auto_apply_ops") or []
    pilots = aw.get("pilot_tenants") or []
    g2_2 = {"ops": aw_ops, "pilot_tenants": len(pilots),
            "ok": bool(aw_ops),  # 白名单空 = 全人工确认——G2-2 自身合法，但 L1 无法开
            "reason": "" if aw_ops else "auto_write.yaml 白名单为空（fail-closed 全人工确认）"}
    lines.append(f"G2-2 auto_write.yaml 白名单: ops={aw_ops} pilot_tenants={len(pilots)} 个"
                 "（文件缺失/清空 = 全人工确认，fail-closed）")

    # G2-3 机检实跑（P2-01：返回码即证据；gate_e2e 需要活栈——不可达时如实登记未执行）
    cc_code, cc_tail = _run_gate(SERVER / "scripts" / "check_contracts.py")
    ge_code, ge_tail = "", ""
    api_up = subprocess.run(["curl", "-sf", "--max-time", "4", "-o", "/dev/null",
                             "http://127.0.0.1/api/v1/health"], capture_output=True).returncode == 0
    if api_up:
        ge_code, ge_tail = _run_gate(REPO / "tools" / "e2e" / "gate_e2e_test.py")
    else:
        ge_code = 1
        ge_tail = "API 经 nginx :80 不可达——gate-e2e 未执行（fail-closed）"
    g2_3_ok = cc_code == 0 and ge_code == 0
    lines.append(f"G2-3 机检(实跑): check_contracts rc={cc_code}（{cc_tail}）; gate-e2e rc={ge_code}（{ge_tail}）")

    # G2-4 对比报告（读最新 nightly 报告，非硬编码文案）
    g2_4 = _nightly_report()
    lines.append(f"G2-4 对比报告: {g2_4.get('file', '无报告文件')} passed={g2_4.get('passed_lines', '-')} "
                 f"failed={g2_4.get('failed_lines', '-')} → {'有报告且无失败行' if g2_4['ok'] else g2_4['reason']}")

    rate_s = f"{g2_5['rate']:.2%}" if g2_5["rate"] is not None else "未出数"
    lines.append(f"G2-5 撤销率门禁 ≤15%: auto_applied={g2_5['applied']} undone={g2_5['undone']} "
                 f"→ rate={rate_s}（分母 0 = 未出数，不输出结论性 PASS）")

    await engine.dispose()
    report = "\n".join(lines)
    print(report)
    out_txt = SERVER / "var" / "gate2_evidence.txt"
    out_txt.write_text(report, encoding="utf-8")
    evidence = {"g2_1": g2_1_rows, "g2_2": g2_2, "g2_3": {"check_contracts_rc": cc_code, "gate_e2e_rc": ge_code,
               "ok": g2_3_ok}, "g2_4": g2_4, "g2_5": g2_5}
    (SERVER / "var" / "gate2_evidence.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report: {out_txt} + gate2_evidence.json")

    # 退出口径（P2-01）：任一证据无法计算/未达 → 非 0（审计可复算；G2-5 分母 0 亦未达）
    all_ok = g2_3_ok and g2_4["ok"] and g2_2["ok"] and g2_5["satisfied"] is True \
        and any(r["satisfied"] for r in g2_1_rows)
    print("GATE-2 五条证据: " + ("ALL SATISFIED" if all_ok else "NOT SATISFIED（如实登记——未满足不开 L1）"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
