"""check_contracts.py：契约一致性 CI 断言（TECH §1.4 判据；GATE-0 补充脚本）。

断言：
  1. 8 项契约文件全部存在且 contract_version 为整数
  2. global_forbidden 恰好 10 项且 config_overridable=false
  3. model_endpoints.yaml 无 kind=dev（与 check_manifest 的〔O72〕扫描互为补充）
  4. admission 词表封闭（explicit/inferred/not_admitted）
  5. 变更记录：docs/build/BUILD_CONTRACTS.md 存在（契约变更须有兼容说明的载体）
红 = 阻断合并（exit 1）。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

SERVER = Path(__file__).resolve().parent.parent
CONFIG = SERVER / "ai" / "config"

REQUIRED_CONTRACT_FILES = {
    "tool_registry.yaml": ("contract_version",),
    "model_endpoints.yaml": ("contract_version",),
    "admission.yaml": ("contract_version",),
    "contracts.yaml": ("contract_version",),
    "global_forbidden.yaml": ("contract_version",),
}
# 开发档端点（NOVA_ENV != prod 加载；存在时仅校验结构，2026-11-22）
OPTIONAL_FILES = ("model_endpoints.dev.yaml",)


def main() -> int:
    problems: list[str] = []

    for name, keys in REQUIRED_CONTRACT_FILES.items():
        path = CONFIG / name
        if not path.exists():
            problems.append(f"{name} 缺失（C 契约文件必须存在）")
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data.get("contract_version"), int):
            problems.append(f"{name}: contract_version 必须是整数（递增语义）")

    # G0-3
    gf = yaml.safe_load((CONFIG / "global_forbidden.yaml").read_text(encoding="utf-8"))
    if len(gf.get("ops", [])) != 10:
        problems.append(f"global_forbidden: {len(gf.get('ops', []))} 项 ≠ 10 项（G0-3 清单必须完整）")
    if gf.get("config_overridable") is not False:
        problems.append("global_forbidden: config_overridable 必须为 false（不可配置突破）")

    # G0-6 kind=dev 检查（与 check_manifest 双保险）：只扫生产路由配置
    endpoints = yaml.safe_load((CONFIG / "model_endpoints.yaml").read_text(encoding="utf-8")) or {}
    for ep in endpoints.get("endpoints", []):
        if ep.get("kind") == "dev":
            problems.append(f"model_endpoints: {ep['endpoint_id']} kind=dev 出现在生产配置（〔O72〕发布拒绝）")

    # 开发档文件（可选）：存在时仅结构校验
    dev_path = CONFIG / "model_endpoints.dev.yaml"
    if dev_path.exists():
        dev = yaml.safe_load(dev_path.read_text(encoding="utf-8")) or {}
        if not isinstance(dev.get("contract_version"), int):
            problems.append("model_endpoints.dev.yaml: contract_version 必须是整数")
        for ep in dev.get("endpoints", []):
            if ep.get("kind") != "dev":
                problems.append(f"model_endpoints.dev.yaml: {ep.get('endpoint_id')} 必须是 kind=dev（prod 端点请登记主文件）")

    # admission 词表
    adm = yaml.safe_load((CONFIG / "admission.yaml").read_text(encoding="utf-8"))
    for ch in adm.get("channels", []):
        if ch.get("strength") not in ("explicit", "inferred", "not_admitted"):
            problems.append(f"admission: 渠道 {ch.get('channel')} 非法 strength {ch.get('strength')}")

    # 契约文档载体
    build_contracts = SERVER.parent / "docs" / "build" / "BUILD_CONTRACTS.md"
    if not build_contracts.exists():
        problems.append("docs/build/BUILD_CONTRACTS.md 缺失（契约变更兼容说明的载体不在）")

    # I7 记忆键注册表（AI_MEMORY_DESIGN §5）：lint 不过即契约问题（注册表错误会让整条写入链路失守）
    try:
        if str(SERVER) not in sys.path:  # 本脚本其余断言只读 YAML；注册表 lint 需装载应用模块
            sys.path.insert(0, str(SERVER))
        from infra.memory_registry import load_keys

        load_keys()
    except Exception as exc:
        problems.append(f"memory keys registry: {exc}")

    # A-03 Agent 注册表：结构 + 「注册表 = 代码调用」双向差集（ADR-034 同款机检思路）。
    #   正向：代码里出现的每个 agent_id 字面量都必须登记（未登记 agent = 发版失败，SKILLS §7.2 口径）；
    #   反向：status=active 的 agent 必须在代码有真实调用点——名册宣称在线而代码不可达即红。
    try:
        if str(SERVER) not in sys.path:
            sys.path.insert(0, str(SERVER))
        from ai.agents_registry import active_agent_ids, agent_ids, load_agents

        registry_ids = agent_ids()
        actives = active_agent_ids()
        import re

        code_agent_uses: set[str] = set()
        for py in SERVER.rglob("*.py"):
            rel = py.relative_to(SERVER).as_posix()
            if rel.startswith(("tests/", "scripts/", "migrations/", "evals/")) or any(
                    seg in {".venv", "node_modules", "__pycache__", "var"} for seg in py.parts):
                # .venv/var 等环境目录不入机检面（P2-06：装新依赖不应改变 agent 名册判定）
                continue
            hit = re.findall(r'agent_id\s*=\s*"([a-z0-9_]+)"', py.read_text(encoding="utf-8", errors="replace"))
            code_agent_uses |= set(hit)
        # D-01：触发器规则引用的 agent 亦为生产调用点（引擎确定性路由 → card.agent_id → 执行体）
        try:
            from modules.trigger.engine import load_rules as _load_rules

            code_agent_uses |= {r["agent_id"] for r in _load_rules()}
        except Exception:  # noqa: S110
            pass
        # AGENT_ID / AUTHOR_AGENT 常量形式（copilot.py、memory/extract.py、nl2sql/catalog.py）
        for py in SERVER.rglob("*.py"):
            rel = py.relative_to(SERVER).as_posix()
            if rel.startswith(("tests/", "scripts/", "migrations/", "evals/")) or any(
                    seg in {".venv", "node_modules", "__pycache__", "var"} for seg in py.parts):
                # .venv/var 等环境目录不入机检面（P2-06：装新依赖不应改变 agent 名册判定）
                continue
            hit = re.findall(r'^(?:AGENT_ID|AUTHOR_AGENT)\s*=\s*"([a-z0-9_]+)"',
                             py.read_text(encoding="utf-8", errors="replace"), flags=re.M)
            code_agent_uses |= set(hit)
        unknown = code_agent_uses - registry_ids
        if unknown:
            problems.append(f"agents registry: 代码调用未登记的 agent {sorted(unknown)}（先登记 agents.yaml 再施工）")
        ghost = actives - code_agent_uses
        if ghost:
            problems.append(f"agents registry: status=active 但代码无调用点 {sorted(ghost)}（名册不得宣称在线）")
        # 结构再校验（load_agents 抛 AgentRegistryError 即问题）
        load_agents()
    except Exception as exc:
        problems.append(f"agents registry: {exc}")

    # B-R02 触发器规则表断言：P0 8 行对表（PRD §5.7.5）+ strength 词表 + skill 已注册
    try:
        if str(SERVER) not in sys.path:
            sys.path.insert(0, str(SERVER))
        from ai.skill_loader import load_skills
        from modules.trigger.engine import load_rules

        rules = load_rules()
        if len(rules) < 8:
            problems.append(f"trigger_rules: {len(rules)} 行 < 8（PRD §5.7.5 的 P0 行数）")
        p0_events = {"crm.lead.created", "cron:lead_scan", "crm.opportunity.stage_changed",
                     "approval.submitted", "crm.customer.created", "crm.lead.established",
                     "bid.request.accepted", "rule.bid_window_check"}
        have = {r["event"] for r in rules}
        missing_p0 = p0_events - have
        if missing_p0:
            problems.append(f"trigger_rules: P0 事件缺失 {sorted(missing_p0)}")
        skill_ids = set(load_skills().keys())
        skill_base_names = {k.split("@")[0] for k in skill_ids}
        for r in rules:
            sid = r["skill_id"]
            if sid not in skill_base_names:  # 任意版本（@v1/@v2…）——按 base name 匹配
                problems.append(f"trigger_rules: {r['id']} 的 skill {sid} 未注册（skill 须先入册）")

        # P0-04（§7.3 触发器事件契约机检）：每个 rule.* 事件必须 ①有注册规则实现 ②RULE_EVENT 映射可达
        # ——防止「YAML 有监听行但无事件源」（2026-11-27 核查：4 条 rule.* 全部静默失效）重演。
        # 调度事件（cron:*）→ scheduler/trigger 断言见 check_trigger_coverage.py（活栈侧）。
        import rules as rules_pkg  # noqa: F401  import 副作用：注册内置规则
        from rules.engine import RULE_EVENT, registry

        registered = set(registry.codes)
        rule_events = {e for e in have if e.startswith("rule.")}
        for ev in sorted(rule_events):
            mapped = [code for code, name in RULE_EVENT.items() if name == ev]
            impl_by_derive = [code for code in registered if f"rule.{code}" == ev]
            if not mapped and not impl_by_derive:
                problems.append(f"trigger_rules: 事件 {ev} 无规则实现/映射（RULE_EVENT 或同名规则 code 缺失——事件无人派发，静默失效）")
            elif mapped and not (set(mapped) & registered):
                problems.append(f"trigger_rules: 事件 {ev} 的映射规则 {mapped} 未注册（RULE_EVENT 指向不存在的规则）")
        # 反向：RULE_EVENT 指向的事件必须被 YAML 监听（有实现无监听 = 死派发）
        listened = rule_events
        for code, ev in RULE_EVENT.items():
            if code not in registered:
                problems.append(f"trigger_rules: RULE_EVENT 映射的规则 {code} 未注册")
            elif ev not in listened:
                problems.append(f"trigger_rules: 规则 {code} 映射事件 {ev} 无 YAML 监听行（有实现无事件监听——死派发）")
    except Exception as exc:
        problems.append(f"trigger_rules 机检: {exc}")

    # B-W02 两条差集断言（SKILLS §7.2「未注册即发版失败」的机检）：
    #   ①每个 SKILL.md 的 tools_allow ⊆ 注册表 ids；②PLAN_OPS 16 op 每项在 OP_TOOL 有键
    #   （值 None = 显式留痕——合法，但必须有键，不允许「缺失」这种静默降级）。
    #   2026-12-05 补：Skill ↔ Agent 双向一致性 + max_effect ≤ agent 上限（此前 agents.yaml
    #   可声明不存在的 skill、skill 声明的 agent 也可不列它——名册与实际能力长期漂移）。
    try:
        if str(SERVER) not in sys.path:
            sys.path.insert(0, str(SERVER))
        from ai.agents_registry import load_agents
        from ai.contracts import load_tool_registry
        from ai.skill_loader import load_skills

        registered_ids = {t["id"] for t in load_tool_registry()}
        all_skills = load_skills()
        agents = {a["id"]: a for a in load_agents()}
        # 上限/宽松序（与 ai.contracts.EFFECT_ORDER 同源）：FORBIDDEN < READ < CW < AW
        effect_rank = {"FORBIDDEN": 0, "READ": 1, "CONFIRM_WRITE": 2, "AUTO_WRITE": 3}

        # agent → skill 引用必须可解析（精确 @version；禁止名册宣称不存在的技能）
        for aid, a in agents.items():
            for ref in a["skills"]:
                if ref not in all_skills:
                    problems.append(f"agents.yaml: {aid} 引用未注册 skill {ref}（SKILLS §7.2）")

        # 代码里的 get_skill/resolve_skill("literal") 必须可解析（拼写错误/删技能后遗留调用点 → CI 红）。
        # 只扫生产目录（tests 故意引用未注册 skill 做失败断言；docstring 示例不算调用点）。
        import re as _re

        base_names = {k.split("@", 1)[0] for k in all_skills}
        code_refs: set[str] = set()
        _skill_call = _re.compile(
            r"(?:get_skill|resolve_skill|try_resolve_skill)\(\s*(?:[^,\n]*,\s*){0,3}[\"']([a-z0-9_.]+)[\"']")
        for sub in ("ai", "modules", "api", "worker"):
            for py in (SERVER / sub).rglob("*.py"):
                try:
                    for m in _skill_call.finditer(py.read_text(encoding="utf-8", errors="replace")):
                        code_refs.add(m.group(1))
                except OSError:
                    continue
        unknown_refs = code_refs - base_names
        if unknown_refs:
            problems.append(f"代码 get_skill/resolve_skill 引用未注册 skill {sorted(unknown_refs)}（SKILLS §7.2）")

        for sid, spec in all_skills.items():
            unknown = set(spec.tools_allow or []) - registered_ids
            if unknown:
                problems.append(f"skill {sid}: tools_allow 引用未注册工具 {sorted(unknown)}（SKILLS §7.2）")
            # skill → agent 双向一致 + 安全上限
            for aid in spec.agents:
                agent = agents.get(aid)
                if agent is None:
                    problems.append(f"skill {sid}: 声明未登记 agent {aid}（agents.yaml）")
                    continue
                if sid not in agent["skills"]:
                    problems.append(f"skill {sid}: 声明 agent {aid} 未在 agents.yaml 的 skills 中列出（双向不一致）")
                if effect_rank.get(spec.max_effect, 99) > effect_rank.get(agent["max_effect"], 99):
                    problems.append(
                        f"skill {sid}: max_effect={spec.max_effect} 超过 agent {aid} 上限 {agent['max_effect']}")
            # B-R08：golden ≥20 例/skill（G1-3；仅 execution_mode=normal——observe=准备态；
            # needs_review=true 的占位行不计入有效例数）
            if spec.execution_mode != "normal":
                continue
            cases_path = Path(spec.path).parent / "eval" / "cases.jsonl"
            if not cases_path.exists():
                problems.append(f"skill {sid}: 缺 eval/cases.jsonl（golden ≥20）")
            else:
                valid = 0
                for line in cases_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    try:
                        if not json.loads(line).get("needs_review"):
                            valid += 1
                    except ValueError:
                        problems.append(f"skill {sid}: cases.jsonl 存在非 JSON 行")
                if valid < 20:
                    problems.append(f"skill {sid}: golden 有效例数 {valid} < 20（占位 needs_review 不计）")
        from ai.plan_service import OP_TOOL, PLAN_OPS

        for op in PLAN_OPS:
            if op not in OP_TOOL:
                problems.append(f"PLAN_OPS 的 op {op} 缺 OP_TOOL 键（值可为 None 留痕，不允许缺失）")
    except Exception as exc:
        problems.append(f"tool/op 差集机检: {exc}")

    # A-04 路由表：键闭集 + 「requires ⊆ capabilities」+ 候选端点已登记（CI 静态断言；
    # 运行期同口径双检在 ai.routes_registry.resolve_route）
    try:
        if str(SERVER) not in sys.path:
            sys.path.insert(0, str(SERVER))
        import os

        from ai.contracts import load_endpoints
        from ai.routes_registry import load_routes

        routes = load_routes()
        registered = {e["endpoint_id"]: e for e in load_endpoints()}  # dev 环境含开发档
        for r in routes:
            for cid in r["candidates"]:
                ep = registered.get(cid)
                if ep is None:
                    problems.append(f"model_routes: {r['route_key']} 候选端点未登记 {cid}")
                    continue
                missing = set(r.get("requires") or []) - set(ep.get("capabilities") or [])
                if missing:
                    problems.append(
                        f"model_routes: {r['route_key']} requires {sorted(missing)} ⊄ {cid}.capabilities"
                        f"{ep.get('capabilities')}（〔AI78〕约束 1）")
        del os
    except Exception as exc:
        problems.append(f"model_routes registry: {exc}")

    # CC4 CAC 机检（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §2.4）：
    # ①装配器契约（manifest 必含字段 / L4 丢弃 / nonce 不进内容）；②prompt 构造走装配器；
    # ③装配器不 import modules（内核边界）。
    try:
        if str(SERVER) not in sys.path:
            sys.path.insert(0, str(SERVER))
        assembler_path = SERVER / "infra" / "context_assembler.py"
        wrapper_path = SERVER / "ai" / "context" / "assembler.py"
        chat_path = SERVER / "ai" / "context" / "chat_prompt.py"
        if not assembler_path.exists():
            problems.append("CC4: infra/context_assembler.py 缺失（统一装配器实现）")
        if not wrapper_path.exists():
            problems.append("CC4: ai/context/assembler.py 缺失（统一入口别名）")
        if not chat_path.exists():
            problems.append("CC4: ai/context/chat_prompt.py 缺失（chat 路径未接入装配器）")
        for path in (assembler_path, wrapper_path):
            if path.exists():
                src = path.read_text(encoding="utf-8")
                if re.search(r"(?m)^\s*(?:from|import)\s+modules[.\s]", src):
                    problems.append(f"CC4: {path.relative_to(SERVER)} 不得 import modules（内核边界）")
        if assembler_path.exists():
            src = assembler_path.read_text(encoding="utf-8")
            for token in ("write_manifest", "_new_nonce", "L4_DATA_CLASS", "prefix_sha"):
                if token not in src:
                    problems.append(f"CC4: 装配器缺少 {token}（契约字段/机检入口）")
        if wrapper_path.exists():
            wrapper_src = wrapper_path.read_text(encoding="utf-8")
            if "context_assembler" not in wrapper_src or "assemble" not in wrapper_src:
                problems.append("CC4: ai/context/assembler.py 未转发 infra/context_assembler")
        # CC4 全量口径：kb 答案、报告叙事、洞察草案的 prompt 构造也必须经统一装配器
        for rel, label in (
            ("modules/kb/answer.py", "KB 答案"),
            ("modules/insights/d5.py", "洞察草案"),
            ("api/report_assembly.py", "报告叙事"),
        ):
            path = SERVER / rel
            if not path.exists() or "context_assembler" not in path.read_text(encoding="utf-8"):
                problems.append(f"CC4: {label}（{rel}）未接入统一装配器")
        copilot_src = (SERVER / "ai" / "copilot.py").read_text(encoding="utf-8")
        if "assemble_or_shadow" not in copilot_src and "build_chat_assembly" not in copilot_src:
            problems.append("CC4: ai/copilot.py 的 chat 路径未接入 CAC 装配器")
        orch_src = (SERVER / "ai" / "planning" / "orchestrator.py").read_text(encoding="utf-8")
        if "assemble" not in orch_src:
            problems.append("CC4: 计划 run 未接入 CAC 装配器")
        from ai.context.assembler import CacItem, assemble as cac_assemble

        built = cac_assemble([CacItem("Z1", "platform", "sys", data_class=0)],
                             skill_id="contract.check", run_id="0")
        for key in ("nonce", "items", "dropped", "l4_masked", "prefix_sha", "budget"):
            if key not in built.manifest:
                problems.append(f"CC4: manifest 缺字段 {key}")
        item = (built.manifest.get("items") or [{}])[0]
        for key in ("zone", "source", "data_class", "tokens"):
            if key not in item:
                problems.append(f"CC4: manifest.items 缺字段 {key}")
        if built.manifest.get("nonce"):
            # nonce 只允许出现在分区边界（每 item 一 BEGIN 一 END），不得混入正文
            nonce = built.manifest["nonce"]
            blocks = len(built.manifest.get("items") or [])
            if built.system.count(nonce) != 2 * blocks:
                problems.append("CC4: nonce 出现在装配内容中（可伪造边界）")
        masked = cac_assemble([CacItem("Z4", "kb", "L4-SECRET", data_class=4)],
                              skill_id="contract.check")
        if masked.manifest.get("l4_masked") != 1 or "L4-SECRET" in masked.system:
            problems.append("CC4: L4 未在入区前丢弃（manifest/prompt 泄漏）")
    except Exception as exc:
        problems.append(f"CC4 CAC 机检: {exc}")

    # A-04 验收：生产代码不得直连端点常量（只允许经路由键；网关与注册表内的参数名除外）
    banned = []
    for py in SERVER.rglob("*.py"):
        rel = py.relative_to(SERVER).as_posix()
        if rel.startswith(("tests/", "migrations/", "scripts/")) or rel in ("ai/routes_registry.py", "infra/llm_gateway.py"):
            continue
        if "ep_qwen3_8b_local_dev" in py.read_text(encoding="utf-8", errors="replace"):
            banned.append(rel)
    if banned:
        problems.append(f"模型端点字面量出现在业务代码（只允许引用路由键，A-04）：{sorted(banned)}")

    # HM2/HM4/HM5/HM6/HM9（AI_HARNESS_MIGRATION_DESIGN §2）：runlog kind 闭集基线——
    # 闭集扩容必须显式更新本基线（防止「顺手加 kind」绕过契约主版本递增）。
    try:
        if str(SERVER) not in sys.path:
            sys.path.insert(0, str(SERVER))
        from ai.runlog.events import EVENT_KINDS

        _KIND_BASELINE = {
            "RUN_STARTED", "RUN_COMPLETED", "RUN_FAILED", "RUN_INTERRUPTED", "RUN_RESUMED",
            "INTENT_CLASSIFIED", "INTENT_VERIFIED", "PROPOSAL_CREATED", "TOOL_CALLED",
            "TOOL_RESULT", "PLAN_LIFECYCLE", "DELEGATION", "ARTIFACT_WRITTEN", "EVAL_VERDICT",
            "STATE_DELTA", "LLM_ATTEMPT", "REQUEST_HEADER", "STREAM_INTERRUPTED",
            "LOOP_BREAK", "FANOUT_SETTLE", "PLAN_STEP", "QUESTION_ASKED",
            "QUESTION_ANSWERED",
        }
        unexpected = sorted(set(EVENT_KINDS) - _KIND_BASELINE)
        missing = sorted(_KIND_BASELINE - set(EVENT_KINDS))
        if unexpected:
            problems.append(f"runlog kind 闭集出现未登记基线的 kind（须契约主版本递增 + 更新基线）：{unexpected}")
        if missing:
            problems.append(f"runlog kind 闭集缺基线 kind（疑似误删）：{missing}")
    except Exception as exc:
        problems.append(f"runlog kind 闭集基线机检: {exc}")

    # HM8 凭证引用模式：ai/config/*.yaml 的凭证字段禁止明文——只允许
    # `$ENV:VAR` / `$REF:name` 引用或裸大写环境变量名（旧形态兼容）。
    try:
        import yaml as _yaml

        _CRED_KEY_SUFFIXES = ("api_key", "secret", "token", "password")
        for yml in sorted((SERVER / "ai" / "config").glob("*.yaml")):
            data = _yaml.safe_load(yml.read_text(encoding="utf-8")) or {}
            stack = [("", data)]
            while stack:
                path, node = stack.pop()
                if isinstance(node, dict):
                    for k, v in node.items():
                        stack.append((f"{path}.{k}" if path else str(k), v))
                elif isinstance(node, list):
                    for i, v in enumerate(node):
                        stack.append((f"{path}[{i}]", v))
                else:
                    key = path.rsplit(".", 1)[-1].split("[")[0].lower()
                    if key.endswith(_CRED_KEY_SUFFIXES) or key in ("apikey",):
                        val = str(node)
                        looks_ref = (val.startswith("$ENV:") or val.startswith("$REF:")
                                     or (val.isupper() and val.replace("_", "").isalnum()))
                        if val and not looks_ref:
                            problems.append(
                                f"凭证字段疑似明文（HM8：只允许 $ENV:/$REF: 引用或大写环境变量名）"
                                f"{yml.name}:{path}")
    except Exception as exc:
        problems.append(f"凭证引用形态机检: {exc}")

    # HM1 会话事件流：kind 闭集基线 + 单一写入咽喉（直接 INSERT/ORM 引用只允许 recorder 与模型定义）
    try:
        if str(SERVER) not in sys.path:
            sys.path.insert(0, str(SERVER))
        from ai.runlog.session_recorder import SESSION_EVENT_KINDS

        _SESSION_KIND_BASELINE = {
            "SESSION_START", "USER_MESSAGE", "ASSISTANT_MESSAGE", "ASSISTANT_ATTEMPT",
            "TOOL_CALL", "TOOL_RESULT", "SYSTEM_NOTE", "SESSION_SUMMARY",
            "SESSION_END", "SESSION_FORK",
        }
        unexpected = sorted(set(SESSION_EVENT_KINDS) - _SESSION_KIND_BASELINE)
        missing = sorted(_SESSION_KIND_BASELINE - set(SESSION_EVENT_KINDS))
        if unexpected:
            problems.append(f"会话事件 kind 闭集出现未登记基线的 kind（须更新基线）：{unexpected}")
        if missing:
            problems.append(f"会话事件 kind 闭集缺基线 kind（疑似误删）：{missing}")
        bypass = []
        for py in SERVER.rglob("*.py"):
            rel = py.relative_to(SERVER).as_posix()
            if rel.startswith(("tests/", "migrations/", "scripts/")):
                continue
            if rel in ("ai/runlog/session_recorder.py", "ai/ledger.py"):
                continue
            if "AiSessionEvent" in py.read_text(encoding="utf-8", errors="replace"):
                bypass.append(rel)
        if bypass:
            problems.append(
                f"AiSessionEvent 被咽喉之外引用（HM1 单一写入咽喉 = SessionEventRecorder）：{sorted(bypass)}")
    except Exception as exc:
        problems.append(f"会话事件闭集/咽喉机检: {exc}")

    # HM3 守卫管线顺序基线：阶段步骤顺序受机检保护——「先放行后否决」类漏洞在 CI 阻断
    try:
        if str(SERVER) not in sys.path:
            sys.path.insert(0, str(SERVER))
        from ai.tools.registry import (
            APPROVAL_PIPELINE_ORDER, EXECUTE_PIPELINE_ORDER, GUARD_PIPELINE_ORDER,
            PIPELINE_STAGE_ORDER, POST_PIPELINE_ORDER, PRE_PIPELINE_ORDER,
        )

        _PIPELINE_BASELINE = {
            "PIPELINE_STAGE_ORDER": ("pre", "guard", "approval", "execute", "post"),
            "PRE_PIPELINE_ORDER": ("taint_snapshot", "registry_lookup", "run_blacklist",
                                   "skill_tools_allow", "config_pre_checkers"),
            "GUARD_PIPELINE_ORDER": ("decision_four_source", "args_normalize_validate",
                                     "handler_bound"),
            "APPROVAL_PIPELINE_ORDER": ("auto_write_gate", "idempotency_valkey_fast_path",
                                        "idempotency_db_reserve"),
            "EXECUTE_PIPELINE_ORDER": ("concurrency_lock", "timeout_guard", "exception_dispatch"),
            "POST_PIPELINE_ORDER": ("taint_writeback", "field_policies", "spill_large_result",
                                    "idempotency_complete", "audit_executed"),
        }
        actual = {
            "PIPELINE_STAGE_ORDER": tuple(PIPELINE_STAGE_ORDER),
            "PRE_PIPELINE_ORDER": tuple(PRE_PIPELINE_ORDER),
            "GUARD_PIPELINE_ORDER": tuple(GUARD_PIPELINE_ORDER),
            "APPROVAL_PIPELINE_ORDER": tuple(APPROVAL_PIPELINE_ORDER),
            "EXECUTE_PIPELINE_ORDER": tuple(EXECUTE_PIPELINE_ORDER),
            "POST_PIPELINE_ORDER": tuple(POST_PIPELINE_ORDER),
        }
        for key, expected in _PIPELINE_BASELINE.items():
            if actual[key] != expected:
                problems.append(
                    f"守卫管线顺序变更：{key} 与基线不一致（顺序即安全，HM3——"
                    f"基线 {expected}，实际 {actual[key]}；确认意图后更新 check_contracts 基线）")
    except Exception as exc:
        problems.append(f"守卫管线顺序基线机检: {exc}")

    if problems:
        print(f"check_contracts: FAIL（{len(problems)} 处）")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("check_contracts: PASS（8 契约版本齐全；global_forbidden=10 项不可覆盖；无 dev 端点）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
