#!/usr/bin/env python3
"""Loop Engineering 六要素自动判定（LE-P1-1；问题清单 §3 LE-P1-1 / 附录 §5 判定表）。

六要素（Addy Osmani 2026-06，arXiv:2611.18571「Agentic Code Review in the Loop」口径）：
  Trigger / Context projection / Authority boundary / Verifier / Stop condition / Write-back rule

判定方式 = 静态断言（AST + 配置文件 + 源码文本），不依赖活栈与模型——G1「本地可跑、
不依赖平台」口径；db 侧行为已有 test_rls_units / test_policy_four_source 覆盖，本脚本断言
「六要素的结构性载体存在且接线」，行为正确性由对应单测保证。任一要素断言失败 → 退出码 1。

用法：python tools/e2e/gate_loop_engineering_test.py（Makefile gate-full / woodpecker 接入）
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent  # tools/e2e/ → 仓库根
SERVER = ROOT / "server"

failures: list[str] = []


def check(name: str, ok: bool, evidence: str) -> None:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {evidence}" if evidence and not ok else ""))
    if not ok:
        failures.append(f"{name}: {evidence}")


def src(rel: str) -> str:
    return (SERVER / rel).read_text(encoding="utf-8")


def parse(rel: str) -> ast.AST:
    return ast.parse(src(rel))


# ---------------------------------------------------------------- 1. Trigger
def element_trigger() -> None:
    print("== 要素 1/6：Trigger（触发器引擎 + P0 规则 + inferred 硬闸）==")
    import yaml

    rules = yaml.safe_load((SERVER / "ai/config/trigger_rules.yaml").read_text(encoding="utf-8"))
    n = len(rules.get("rules") or [])
    check("trigger_rules.yaml ≥ 8 行 P0", n >= 8, f"实际 {n} 行（PRD §5.7.5 P0 8 行）")
    eng = src("modules/trigger/engine.py")
    check("触发器引擎存在（确定性路由，不过 LLM）", "def match" in eng or "match(" in eng,
          "modules/trigger/engine.py 无 match 入口")
    check("inferred 硬闸（strength=inferred 永不自动写）",
          "inferred" in eng and "inferred" in src("worker/trigger_tasks.py"),
          "engine/执行体缺 inferred 词——硬闸落点缺失")
    cc = src("scripts/check_contracts.py")
    check("CI 断言：check_contracts 对表 trigger_rules 行数与 P0 事件",
          "trigger_rules" in cc and "PRD §5.7.5" in cc, "check_contracts 缺 trigger 断言")


# ---------------------------------------------------------------- 2. Context projection
def element_context() -> None:
    print("== 要素 2/6：Context projection（run/trace 贯穿 + 租户绑定）==")
    led = src("ai/ledger.py")
    check("记账事实源带 run_id/trace_id（跨表深链键）",
          "trace_id" in led and "run_id" in led, "ledger.py 缺 trace_id/run_id 列")
    gw = src("infra/llm_gateway.py")
    check("网关每次调用生成 trace_id 并落 llm_calls",
          "new_trace_id" in gw and "trace_id=trace_id" in gw,
          "llm_gateway 未接 trace_id 三处同值")
    # 结构断言替代逐字符排版比对：只看「流式函数体内的 _record_llm_call 是否带 trace_id」。
    # 原断言把续行缩进写死（8 空格），实现侧任一合法换行/缩进调整都会误报。
    stream_src = gw.split("async def stream_chat_completion", 1)[-1].split("async def _load_endpoints", 1)[0]
    check("流式路径 llm_calls 同样落 trace_id（三处同值不断裂）",
          "_record_llm_call" in stream_src and "trace_id=trace_id" in stream_src,
          "stream 记账缺 trace_id=trace_id")
    otel = src("infra/otel.py")
    check("OTel GenAI 快照钉扎说明在埋点元数据（§6.6 工程要求）",
          "semantic-conventions-genai" in otel, "otel.py 未记录对照快照标识")


# ---------------------------------------------------------------- 3. Authority boundary
def element_authority() -> None:
    print("== 要素 3/6：Authority boundary（权威四源交集 + 两闸）==")
    tree = parse("ai/policy/kernel.py")
    fn = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
               and n.name == "declare_effect"), None)
    check("declare_effect 存在", fn is not None, "kernel.py 无 declare_effect")
    body = ast.dump(ast.Module(body=ast.unparse(fn).split("def")[1:2] and fn.body, type_ignores=[])) if fn else ""
    # decisions 列表四元素（权威四源：global_forbidden / rbac / agent / skill）
    has_list = "decisions = [" in ast.unparse(fn) if fn else False
    check("decisions 恒为列表（「四源为列表」验收）", has_list, "declare_effect 无 decisions 列表")
    text_fn = ast.unparse(fn) if fn else ""
    for token, label in (("check_global_forbidden", "源1 全局禁列"),
                         ("rbac_ok", "源2 执行人 RBAC"),
                         ("agent_max", "源3 Agent 能力"),
                         ("skill_max", "源4 Skill 白名单")):
        check(f"{label} 进交集", token in text_fn, f"declare_effect 缺 {token}")
    check("overlay 收窄单独聚合（D25 运行期生效点，不占四源位）",
          "overlay_max" in text_fn and "OVERLAY" in text_fn, "overlay 收窄缺失")
    check("两闸在 kernel（密级 DATA_CLASS + 污点 TAINT_CAP）",
          "DATA_CLASS" in text_fn and "TAINT_CAP" in text_fn, "两闸未入 kernel")
    four = SERVER / "tests/test_policy_four_source.py"
    check("16 组正交测试存在（2^4 全组合）", four.exists() and "itertools.product" in four.read_text(encoding="utf-8"),
          "tests/test_policy_four_source.py 缺失或无正交覆盖")
    reg = src("ai/tools/registry.py")
    check("Agent 能力源运行期注入（agents.yaml 门禁 → _agent_capability）",
          "_agent_capability" in reg and "agent_max=_agent_capability" in reg,
          "registry.decide 未注入 agent_max")
    adm = src("ai/contracts.py")
    check("admission 运行期判定函数（渠道→强度，fail-closed）",
          "def resolve_strength" in adm and '"not_admitted"' in adm,
          "resolve_strength 缺失或非 fail-closed")
    cop = src("ai/copilot.py")
    check("admission 有运行期消费者（copilot 渠道硬闸）",
          "resolve_strength" in cop, "copilot 入口未消费 admission")


# ---------------------------------------------------------------- 4. Verifier
def element_verifier() -> None:
    print("== 要素 4/6：Verifier（门禁链常驻）==")
    mk = (ROOT / "Makefile").read_text(encoding="utf-8")
    for script in ("check_architecture", "check_contracts", "check_manifest", "check_undefined_names"):
        check(f"Makefile gate 串 {script}", script in mk, f"Makefile 缺 {script} 调用方")
    check("Makefile gate-full 含 golden + gate-e2e + db-tests",
          "gate-full" in mk and "golden" in mk and "gate_e2e_test" in mk,
          "gate-full 链不完整")
    wp = ROOT / ".woodpecker.yml"
    check("Woodpecker 流水线存在且串静态机检 + 单测 + db 用例",
          wp.exists() and "check_architecture" in wp.read_text(encoding="utf-8")
          and "pytest -m db" in wp.read_text(encoding="utf-8"),
          ".woodpecker.yml 缺失或链不全")
    check("nightly eval 挂 scheduler（G2 nightly 载体）",
          "eval_nightly_job" in src("scheduler/main.py"), "scheduler 无 nightly 作业")


# ---------------------------------------------------------------- 5. Stop condition
def element_stop() -> None:
    print("== 要素 5/6：Stop condition（试点停点 fail-closed）==")
    ps = src("ai/plan_service.py")
    check("pilot 租户白名单空 = AUTO_WRITE 全局停用（fail-closed）",
          "is_pilot_tenant" in ps and "if not PILOT_TENANTS" in ps and "return False" in ps,
          "pilot 停点缺失或非 fail-closed")  # 2026-12-09 断言跟进 1bf1d68 重构：白名单集合移入配置模块，停点语义不变
    check("GATE-2 窗口判定存在（7 天或 ≥200 次）",
          "observe_window_satisfied" in ps, "GATE-2 窗口判定缺失")
    led = src("ai/ledger.py")
    check("ai_observed_action 表已建（G2-1 数据源）",
          "ai_observed_action" in led, "ledger 缺 observe 表")
    aw = SERVER / "ai/config/auto_write.yaml"
    check("AUTO_WRITE 白名单唯一载体 auto_write.yaml（A-08）", aw.exists(), "auto_write.yaml 不存在")
    if aw.exists():
        data = yaml_safe(aw)
        # 停点断言两态（2026-11-27 首个 L1 开闸后升级）：
        #   pilot_tenants 空 = 全局停用（fail-closed 显式停点，合法）；
        #   pilot_tenants 非空 = 必须有 GATE-2 五条证据文件随行且 ALL SATISFIED（§9.1「证据不足即不开」）
        pilots = (data.get("pilot_tenants") or []) if isinstance(data, dict) else []
        if not pilots:
            check("pilot_tenants 空名单 = 全局停用（当前停点状态显式）", True, "空名单（fail-closed 停点）")
        else:
            ev = SERVER / "var/gate2_evidence.json"
            ok = False
            detail = "pilot_tenants 非空但无 var/gate2_evidence.json（GATE-2 证据未随行——不得开闸）"
            if ev.exists():
                try:
                    import json as _json

                    e = _json.loads(ev.read_text(encoding="utf-8"))
                    g25 = e.get("g2_5") or {}
                    g21 = e.get("g2_1") or []
                    g23 = (e.get("g2_3") or {}).get("ok")
                    satisfied = bool(g23) and g25.get("satisfied") is True and any(
                        r.get("satisfied") for r in g21)
                    ok = satisfied
                    detail = (f"G2-1 satisfied={any(r.get('satisfied') for r in g21)} / "
                              f"G2-3 ok={g23} / G2-5 rate={g25.get('rate')} satisfied={g25.get('satisfied')}")
                except Exception as exc:
                    detail = f"gate2_evidence.json 解析失败: {exc}"
            check("pilot_tenants 非空须有 GATE-2 五条证据随行（§9.1 证据不足即不开）", ok, detail)


# ---------------------------------------------------------------- 6. Write-back rule
def element_writeback() -> None:
    print("== 要素 6/6：Write-back rule（Plan 八态 + 审计哈希链接入写路径）==")
    ps = src("ai/plan_service.py")
    states = {"pending", "accepted", "modified", "rejected", "expired",
              "stale", "blocked", "superseded", "executed", "execution_failed"}
    missing = [s for s in ("modified", "stale", "blocked", "superseded") if s not in ps]
    check("八态赋值路径存在（modified/stale/blocked/superseded）", not missing,
          f"缺状态 {missing}")
    check("审计哈希链接入 Plan 写路径（_audit → audit_write）",
          "_audit(session" in ps and "audit_write" in ps, "plan_service 写路径未接哈希链")
    audit_n = ps.count("await _audit(session")
    check("哈希链写点覆盖（create/accept/reject/execute/undo/observe/overlay ≥ 8 点）",
          audit_n >= 8, f"实际 {audit_n} 个写点")
    ac = src("infra/audit_chain.py")
    check("哈希链三件（row_hash/prev_hash/seq 按日分段）+ 日锚点",
          "row_hash" in ac and "prev_hash" in ac and "seal_yesterday" in ac and "verify_day" in ac,
          "audit_chain.py 结构不全")
    check("日锚点作业挂 scheduler", "audit_anchor_job" in src("scheduler/main.py"),
          "scheduler 无封段作业")


def yaml_safe(p: Path):
    import yaml
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def main() -> int:
    print("== Loop Engineering 六要素判定（LE-P1-1）==")
    element_trigger()
    element_context()
    element_authority()
    element_verifier()
    element_stop()
    element_writeback()
    if failures:
        print(f"\n== FAIL：{len(failures)} 项断言未过（六要素结构性载体缺失）==")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\n== PASS：六要素全部有结构载体且接线（loop_engineering_baseline 绿）==")
    return 0


if __name__ == "__main__":
    sys.exit(main())
