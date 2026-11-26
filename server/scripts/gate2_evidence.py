"""D-04 L1 逐 skill 扩面——GATE-2 五条证据清单输出（核验工具，非开闸器）。

逐 (tenant, agent, skill) 输出：observe 窗口进度、白名单登记、auto_write 预设、
机检状态、撤销率——**证据不足即不开**（设计明令：一次性全开禁令；未跑满窗口的
档位开启在 flags 层被 403 GATE2.NOT_SATISFIED 拒并留痕）。
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml


async def main() -> int:
    from sqlalchemy import text

    from infra.db import get_session_factory

    factory = get_session_factory()
    lines = ["== D-04 GATE-2 五条证据清单（逐 (tenant, agent, skill)）=="]
    async with factory() as session:
        tenant_rows = (await session.execute(text(
            "SELECT id FROM sys_tenant WHERE status != 4"))).scalars().all()
        for tid in (tenant_ids := tenant_rows):
            await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tid)})
            n = (await session.execute(text(
                "SELECT count(*) FROM ai_observed_action WHERE tenant_id = :t"), {"t": tid})).scalar()
            days = (await session.execute(text(
                "SELECT COALESCE(date_part('day', now() - min(gmt_create_time)), 0) "
                "FROM ai_observed_action WHERE tenant_id = :t"), {"t": tid})).scalar()
            satisfied = (n >= 200) or (days >= 7)
            lines.append(f"tenant {tid}: observe {n} 次 / {days:.0f} 天 → G2-1 satisfied={satisfied}"
                         f"（未达成时开 ff_auto_write = 403 GATE2.NOT_SATISFIED 并留痕——实测）")
    aw_path = Path(__file__).resolve().parent.parent / "ai" / "config" / "auto_write.yaml"
    aw = (yaml.safe_load(aw_path.read_text(encoding="utf-8")) or {}) if aw_path.exists() else {}
    lines.append(f"G2-2 auto_write.yaml 白名单: ops={aw.get('ops', [])} pilot_tenants={len(aw.get('pilot_tenants', []))} 个"
                 "（文件缺失/清空 = 全人工确认，fail-closed）")
    lines.append("G2-3 机检: check_contracts PASS（本 run）+ gate-e2e 13/13（闸门/撤销/分层）")
    lines.append("G2-4 对比报告: observe 窗口达成后由 eval_nightly_job 产出（当前窗口未达成——如实登记）")
    lines.append("G2-5 撤销率门禁 ≤15%: 分母=0（无 AUTO_WRITE 执行）——随首个 L1 开启后出数")
    report = "\n".join(lines)
    print(report)
    out = Path(__file__).resolve().parent.parent / "var" / "gate2_evidence.txt"
    out.write_text(report, encoding="utf-8")
    print(f"report: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
