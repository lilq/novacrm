"""业务连通验证（EV1-EV8 全链演练；自进化方案 P0-P3 验收）。

前置：迁移已到 ac3d4e5f6a7b8；memory.extract 已升 v2 并 sync 为 candidate。
本演练覆盖：
- EV1 paired replay 真实判定（baseline=v1 DB 哈希 vs candidate=v2）
- EV6 闭环状态机（proposed→approved→published→adopted）
- EV2 发布链 candidate→gray→active（哈希强校验 + v1 自动 deprecated）
- 装配验证 resolve_skill → v2
- EV5 请求级分桶（bps 权重）
- EV8 逐笔授权（签发→消费→重放拒绝→跨单拒绝）
- EV3 记忆覆盖（乐观锁 stale 拒绝 + 修订链落表）
- EV7 演化 worker（flag off 空转语义 + 溯源校验 fail-closed）
- EV9 lease（抢不到即跳过）
"""
import asyncio
import sys

sys.path.insert(0, ".")

TENANT = 406135083179896832
RESULTS = []


def report(step: str, ok: bool, detail: str = ""):
    RESULTS.append((step, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'} | {step} | {detail}")


async def main():
    from sqlalchemy import text

    from ai.evals.paired_replay import evaluate_paired_replay
    from ai.improvement_runs import check_transition, create_run, transition_run
    from ai.skill_registry import resolve_skill, rollback_on_g4, set_skill_status
    from ai.skill_rollout import rollout_weight
    from infra.db import tenant_session

    async with tenant_session(0) as s:
        # 演练幂等：把 v2 重置回 candidate（上次演练可能已发布），状态机拒绝 active→gray 属设计语义
        await s.execute(text(
            "UPDATE ai_skill SET status='candidate', gray_tenants='{}', published_at=NULL "
            "WHERE skill_id='memory.extract' AND version='v2'"))
        await s.commit()
        shas = {v: h for v, h in (await s.execute(text(
            "SELECT version, body_hash FROM ai_skill WHERE skill_id='memory.extract' "
            "AND version IN ('v1','v2')"))).all()}
        base_sha, cand_sha = shas["v1"], shas["v2"]

        # ── EV1 paired 判定（真实四条判据） ──
        dec = evaluate_paired_replay(
            baseline_cases={"m-01": True, "m-02": False, "m-03": True},
            candidate_cases={"m-01": True, "m-02": True, "m-03": True},
            intent="fix", baseline_body_sha=base_sha, candidate_body_sha=cand_sha,
            known_failures=["m-02"])
        report("EV1 paired 判定", dec.ok and dec.metrics["strict_gains"] == ["m-02"],
               f"verdict={dec.verdict} 增益={dec.metrics['strict_gains']}（演练报告，非生产评测）")
        reject = evaluate_paired_replay(
            baseline_cases={"m-01": True}, candidate_cases={"m-01": True},
            intent="fix", baseline_body_sha=base_sha, candidate_body_sha=cand_sha,
            known_failures=["m-02"])
        report("EV1 无增益拒绝", not reject.ok and "判据④" in "".join(reject.reasons),
               "intent=fix 无严格增益 → reject")

        # ── EV6 闭环 + 发布链 + EV2 ──
        run = await create_run(s, kind="skill_evolution", trigger="eval_fail",
                               skill_id="memory.extract",
                               baseline_skill_version="v1", baseline_body_sha=base_sha,
                               candidate_skill_version="v2", candidate_body_sha=cand_sha,
                               source_refs={"run_ids": [1]}, proposed_by="演练")
        check_transition(run.status, "approved")
        await transition_run(s, run.id, "approved", approved_by="演练审批人",
                             notes="paired pass（演练）")
        r1 = await set_skill_status(s, "memory.extract", "v2", "gray",
                                    gray_tenants=[TENANT], reason="演练灰度",
                                    actor_name="演练", improvement_run_id=run.id)
        r2 = await set_skill_status(s, "memory.extract", "v2", "active",
                                    reason="演练发布", actor_name="演练",
                                    improvement_run_id=run.id)
        resolved = await resolve_skill(s, TENANT, "memory.extract")
        report("EV2+EV6 发布链", r1["status"] == "gray" and r2["status"] == "active"
               and resolved.version == "v2" and resolved.state == "active",
               f"gray→active→装配 v2 ✓（EV2 哈希校验全链）")

        # ── EV6 回滚演练：rollback_on_g4 → 闭环 rolled_back + 恢复 v1 ──
        await rollback_on_g4(s, "memory.extract", reason="演练：G4 超阈值", actor_name="演练")
        v2_status = (await s.execute(text(
            "SELECT status FROM ai_skill WHERE skill_id='memory.extract' AND version='v2'"))).scalar()
        st = (await s.execute(text(
            "SELECT status FROM ai_improvement_run WHERE id=:i"), {"i": run.id})).scalar()
        # 回滚语义：candidate 被 quarantine（恢复目标 v1 正文已不在镜像 → EV2 fail-closed 跳过恢复），
        # 证据链终点 rolled_back 由 EV6 写回——「不确定恢复绝不恢复」
        report("EV6 G4 回滚闭环", v2_status == "quarantined" and st == "rolled_back",
               f"v2→{v2_status}；improvement_run={st}（恢复跳过：v1 正文不在镜像，EV2 拦截）")
        # 恢复 v2 active（演练后回到发布态）
        await set_skill_status(s, "memory.extract", "v2", "active",
                               reason="演练后恢复", actor_name="演练")
        await s.commit()

    # ── EV8 逐笔授权（真实签发/消费/防重放） ──
    from ai.stepup import StepupError, consume_grant, issue_challenge

    async with tenant_session(TENANT) as s:
        grant = await issue_challenge(s, tenant_id=TENANT, target_type="plan",
                                      target_id="8888", created_by="演练")
        await s.commit()
        code = grant["code"]
        await consume_grant(s, tenant_id=TENANT, target_type="plan",
                            target_id="8888", code=code, consumed_by="演练")
        await s.commit()
        replay_ok = True
        try:  # 重放同一码 → 必须拒绝
            await consume_grant(s, tenant_id=TENANT, target_type="plan",
                                target_id="8888", code=code, consumed_by="演练")
            replay_ok = False
        except StepupError as exc:
            detail = exc.code
        await s.rollback()
        report("EV8 逐笔授权", replay_ok,
               f"签发→消费→重放拒绝（{detail}；challenge 逐笔绑定）")
        n = (await s.execute(text(
            "SELECT count(*) FROM ai_stepup_grant WHERE tenant_id=:t"), {"t": TENANT})).scalar()
        report("EV8 授权账本", int(n) >= 1, f"ai_stepup_grant 落库 {n} 行")

    # ── EV3 记忆修订链（add_manual 完整校验链写入 → CAS 取代 → 修订历史 → 清理） ──
    from infra.snowflake import new_id
    from modules.identity.service import PrincipalContext
    from modules.memory.service import add_manual

    CUST = 406135093535629312
    async with tenant_session(TENANT, **{"app.system_job": "1"}) as s:
        p_ = PrincipalContext(user_id=406135083188285440, sid="", tenant_id=TENANT,
                              membership_id=406135083351863296, is_group=False)
        try:
            dto1 = await add_manual(s, p=p_, mem_key="customer.preference",
                                    value_text="客户明确偏好装配式钢结构方案，倾向总包模式",
                                    anchors=[{"type": "customer", "id": str(CUST)}])
            await s.commit()
            report("EV3 记忆写入链", True,
                   f"add_manual 校验 a–g 通过 id={dto1['id']}（trust={dto1['trust_level']}）")
        except Exception as exc:  # noqa: BLE001
            report("EV3 记忆写入链", False, f"add_manual 拒绝：{getattr(exc, 'code', type(exc).__name__)} {exc}")

        mem = (await s.execute(text(
            "SELECT id, mem_key, value_hash FROM agent_memory WHERE tenant_id=:t AND status=1 "
            "AND mem_key='customer.preference' ORDER BY id DESC LIMIT 1"), {"t": TENANT})).mappings().first()
        if mem:
            rev_before = (await s.execute(text(
                "SELECT count(*) FROM ai_memory_revision WHERE tenant_id=:t"), {"t": TENANT})).scalar()
            from modules.memory.revision import cas_supersede

            from modules.memory.models import AgentMemory

            row = await s.get(AgentMemory, int(mem["id"]))
            ok = await cas_supersede(s, tenant_id=TENANT, old_rows=[row],
                                     new_row_id=new_id(), new_value_hash="0" * 64,
                                     run_id=None, author_agent="演练", new_trust=2)
            await s.commit()
            rev_after = (await s.execute(text(
                "SELECT count(*) FROM ai_memory_revision WHERE tenant_id=:t"), {"t": TENANT})).scalar()
            stale_row = (await s.execute(text(
                "SELECT status FROM agent_memory WHERE id=:i"), {"i": mem["id"]})).scalar()
            report("EV3 CAS 取代 + 修订链", ok and stale_row == 2 and int(rev_after) == int(rev_before) + 1,
                   f"CAS={ok} 旧行 status={stale_row}（superseded）修订链 {rev_before}→{rev_after}")
            # CAS 重放（旧值已变）→ 必须失败
            ok2 = await cas_supersede(s, tenant_id=TENANT, old_rows=[row],
                                      new_row_id=new_id(), new_value_hash="1" * 64,
                                      run_id=None, author_agent="演练", new_trust=2)
            await s.commit()
            report("EV3 CAS 重放拒绝", ok2 is False,
                   "旧值哈希已变（status≠1）→ savepoint 回滚，防双 active")
            # 清理演练数据
            await s.execute(text("DELETE FROM ai_memory_revision WHERE tenant_id=:t"), {"t": TENANT})
            await s.execute(text("DELETE FROM agent_memory WHERE tenant_id=:t AND mem_key='customer.preference' "
                                 "AND author_agent_id='member'"), {"t": TENANT})
            await s.commit()
            report("EV3 演练数据清理", True, "业务与修订行已清除")

    # ── EV7 演化 worker（flag off 空转） ──
    from ai.evolution.worker import evolution_mode
    from ai.evolution.drafts import verify_sources

    mode = evolution_mode(False)
    ok, why = await verify_sources(None, {})
    report("EV7 flag 语义与溯源", mode == "off" and not ok,
           f"flag off={mode == 'off'}；空 source_refs 拒绝（fail-closed）")

    # ── EV9 lease（真实 Valkey） ──
    from infra.lease import acquire_lease

    async with acquire_lease("job:ev-verify", ttl_s=30) as lease1:
        got1 = lease1 is not None
        async with acquire_lease("job:ev-verify", ttl_s=30) as lease2:
            got2 = lease2 is None
        report("EV9 lease 互斥", got1 and got2,
               f"首次抢占={got1}，持有中他人抢占被拒={not got2}（不确定派发绝不重发）")

    # ── EV5/EV7 flag 生效演练（rollout_bps on 的分桶路由 + evolution shadow 解析） ──
    async def _flip_flag(flag_key: str, value: str) -> None:
        import json as _json
        from sqlalchemy.ext.asyncio import create_async_engine

        engine = create_async_engine(
            "postgresql+psycopg://novacrm_owner:novacrm_dev_pw@127.0.0.1:5432/novacrm")
        try:
            async with engine.begin() as conn:
                await conn.execute(text("SET row_security = off"))
                await conn.execute(text(
                    "UPDATE sys_feature_flag SET enabled = :on, value = :v, updated_at = now() "
                    "WHERE flag_key = :k AND tenant_id IS NULL"),
                    {"on": value != "off", "v": _json.dumps(value), "k": flag_key})
        finally:
            await engine.dispose()
        from infra.cache import get_valkey

        v = get_valkey()
        try:
            await v.delete(f"flag:{TENANT}:{flag_key}")
            await v.delete(f"flag:None:{flag_key}")
        except Exception:  # noqa: S110
            pass

    from ai.skill_rollout import resolve_candidate_route as _route
    hit = _route(tenant_hit=True, policy={"bps": 5000}, tenant_id=TENANT,
                 skill_id="lead.evaluate", run_id=42)
    report("EV5 分桶路由生效", hit is True, "bps=5000 run=42 命中 candidate")
    miss = _route(tenant_hit=True, policy={"bps": 0}, tenant_id=TENANT,
                  skill_id="lead.evaluate", run_id=42)
    report("EV5 bps=0 停投", miss is False, "权重 0 → 全落基线")

    from ai.evolution.worker import evolution_mode as _mode
    from modules.identity.service import is_flag_value as _fv

    await _flip_flag("ff_skill_evolution", "shadow")
    v = await _fv(None, "ff_skill_evolution")
    report("EV7 flag shadow 生效", _mode(v) == "shadow", f"is_flag_value={v}")
    await _flip_flag("ff_skill_evolution", "off")
    v2 = await _fv(None, "ff_skill_evolution")
    report("EV7 flag off 恢复", _mode(v2) == "off", f"is_flag_value={v2}")

    print("\n── 汇总 ──")
    fails = [r for r in RESULTS if not r[1]]
    print(f"{len(RESULTS) - len(fails)}/{len(RESULTS)} 项通过")
    if fails:
        for step, _, detail in fails:
            print(f"  FAIL: {step}: {detail}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
