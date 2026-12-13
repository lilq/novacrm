# NovaCRM 门禁入口（A-01，实施路线 v1.2 §3.1）
#
# 分级（fail-closed：环境不满足即红，不静默跳过）：
#   make gate        本地快速门禁 = 4 个静态机检脚本 + check_undefined_names + pytest 单测（-m "not db"）
#   make web-check   前端门禁   = tsc -b + vitest run + vite build（阶段 0.5；CI 的 web job 跑同一对命令）
#   make gate-all    gate + web-check（本地全量；CI 拆两个 job 跑同一对）
#   make gate-full   完整门禁   = gate + 治理列断言 + pytest -m db（RLS 双租户）+ golden + gate E2E
#                    前置：compose 栈在跑（PG 已映射 127.0.0.1:5432、API 经 nginx :80、模型 :8088）
#   make nightly     gate-full + golden 报告落盘（var/nightly_golden_<ts>.txt）
#   make release-gate gate-full + 评测资产严格 lint + G1 门禁落库（AI_EVAL §5.2/§5.3）
#
# Woodpecker 接入前，红线的阻断以本入口为准（提交前人工执行 make gate）；
# .woodpecker.yml 为接入后的同一门禁（结构对齐本文件的三段）。
# P2-06：PY 支持 ?= 环境覆盖（make gate PY=$HOME/other-venv/bin/python）；
# 默认 server/.venv 不存在时给出明确指引而非 python not found（环境漂移可发现）。
PY ?= $(CURDIR)/server/.venv/bin/python
# 用 command -v 判断（绝对路径或 PATH 命令名如 python3 均可）；$(wildcard) 对裸命令名恒空会误报
ifeq ($(shell command -v "$(PY)" 2>/dev/null),)
  $(error 指定的 Python 不存在：$(PY) —— 先建 server/.venv（pip install -r server/requirements.txt）或 make <target> PY=<venv-python> 覆盖)
endif

.PHONY: gate web-check gate-all mobile-bundle mobile-e2e static-checks schema-check unit-tests gate-full golden gate-e2e loop-engineering nightly doctor bootstrap rag-gate agentic-rag-eval trajectory-eval eval-assets-strict redteam-record release-gate eval-judge-check g3-gate g4-gate g4-collect runner-default-gate eval-effect eval-langfuse-check eval-metrics eval-review-status perf-smoke perf-selfcheck perf-seed perf-run perf-gate perf-special perf-nightly

# 本地模型与 reranker 联调凭据（可用环境覆盖；生产档由 .env/密钥管理注入）
RAG_LLM_KEY ?= nova-dev-local-key
RAG_RERANK_KEY ?= nova-dev-rerank-key
RAG_EMBED_MODEL_PATH ?= /home/lileiqiang/models/Qwen/Qwen3-Embedding-0.6B
# 轨迹评测租户（0 = 评测租户；试点租户可按需覆盖）
TRAJECTORY_TENANT ?= 0

gate: static-checks deps-check unit-tests
	@echo "== gate: PASS（静态机检 + 依赖自检 + 单测；完整门禁跑 make gate-full）=="

static-checks:
	cd server && $(PY) scripts/run_redteam.py            # B-R08 红线 authz 组(离线确定性;〔E23〕规模随复核增长)
	cd server && $(PY) scripts/check_eval_assets.py      # 评测资产结构/规模/去重/隐私 lint（AI_EVAL §5.1）
	cd server && $(PY) scripts/sync_langfuse_eval.py --dry-run  # Git→平台同步清单（离线；AI_EVAL §5.4）
	cd server && $(PY) scripts/eval_all_skills.py --dry-run     # 通用 G2 runner 用例结构（离线）
	cd server && $(PY) -m pytest ai/evals -q             # 红线 pytest 套件（此前未接 CI）
	cd server && $(PY) scripts/check_architecture.py
	cd server && $(PY) scripts/check_contracts.py
	cd server && $(PY) scripts/check_manifest.py
	cd server && $(PY) scripts/verify_catalog.py          # HM7 生成式目录新鲜度（文档=代码，fail-closed）
	cd server && $(PY) scripts/check_undefined_names.py
	cd server && $(PY) scripts/check_component_parity.py  # C-R10 双端 aiui 导出集合 1:1（P1-05 机检）
	cd server && $(PY) scripts/check_page_parity.py       # 阶段0.1 双端页面能力矩阵（〔R6〕口径；缺口显式化）
	cd server && $(PY) scripts/check_ui_atoms.py          # 阶段2 前端机检：无裸原子标签、中性/品牌色阶走 token
	cd server && $(PY) scripts/check_tokens.py            # 阶段4.3 token 单一事实源：web/mobile 与 tokens.json 一致
	cd server && $(PY) scripts/check_file_size_ratchet.py  # W3.4 文件大小棘轮（现有不增、新增≤500）
	cd server && $(PY) scripts/check_lint_ratchet.py       # W0.4 静默 except 棘轮（S110/BLE001 只降不升）
	cd server && $(PY) scripts/check_perf_parity.py        # GATE-P 静态段：Python/k6 判定口径逐键一致（PERF_DESIGN §8.3）

# ORM ↔ DB 列集合/默认值比对（§7.1：迁移漏列在提交前暴露，不等接口 500）。
# 需 owner 通道（ALTER 权限无关，读 information_schema 即可；app 角色即可跑）。
schema-check:
	cd server && NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  $(PY) scripts/check_schema_drift.py
	cd server && NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  $(PY) scripts/check_endpoint_sync.py

loop-engineering:
	$(PY) tools/e2e/gate_loop_engineering_test.py        # LE-P1-1 六要素判定(Trigger/Context/Authority/Verifier/Stop/Write-back)

unit-tests:
	cd server && $(PY) -m pytest -m "not db" -q

# 前端门禁（阶段 0.5）：与 CI 的 web job 同一命令，避免「本地绿、CI 红」。
# 不并入 gate：server-gate job 不装 node，并入会让该 job 永久红（fail-closed 不等于制造环境依赖）。
web-check:
	cd apps/web && pnpm exec tsc -b
	cd apps/web && pnpm exec vitest run
	cd apps/web && pnpm exec vite build

gate-all: gate web-check

# 移动端打包冒烟（阶段 4.4）：验证 Metro 能解析 `@nova/shared/schemas`——zod v4 的 ESM 需要
# babel 插件 + transformIgnorePatterns 白名单（两处配置在 apps/mobile 下）。不进 gate：
# 需要 Metro/Hermes，约 1 分钟；CI 由 workspace-test 的 jest 兜底。
# iOS 端到端五条链路（阶段 4.7）：需 macOS + 模拟器 + 演示后端种子账号。
# 定位是**发布前人工证据**（计划 §7 4.5）：不进合并门禁——云端 workflow 只跑登录一条，
# 因为其余四条依赖真实演示数据，跑在 CI 上会把「数据漂移」误报成「回归」。
mobile-e2e:
	for f in tools/ci/maestro-ios-*.yaml; do echo "== $$f"; maestro test "$$f" || exit 1; done

mobile-bundle:
	cd apps/mobile && npx react-native bundle --platform android --dev false \
	  --entry-file index.js --bundle-output /tmp/nova-bundle.js --assets-dest /tmp/nova-assets

# 依赖锁生成（W0.1）：uv pip compile 产出 base/dev（带 hash）与 heavy（无 hash）
gen-locks:
	cd server && $(PY) -m uv pip compile requirements.in -o requirements.lock.txt --generate-hashes
	cd server && $(PY) -m uv pip compile requirements.in requirements-dev.txt -o requirements-dev.lock.txt --generate-hashes
	cd server && $(PY) -m uv pip compile requirements-heavy.in -o requirements-heavy.lock.txt

# 自治评审（W2.4）：直连 DB 生成晋级建议（需 PG；离线用 scripts/autonomy_review.py --metrics-file）
TENANT ?= 0
autonomy-review:
	cd server && $(PY) scripts/autonomy_review.py --db --tenant $(TENANT)

# 迁移回滚演练（W3.5）：head -> -1 -> head（需 NOVA_MIGRATION_URL）
migration-roundtrip:
	cd server && $(PY) scripts/migration_roundtrip.py

# 检索消融（W3.2）：对比关掉某召回路的 top-k 差异（需活库+模型）
kb-ablation:
	cd server && $(PY) scripts/kb_ablation.py --tenant 0

# ── 性能测试（PERF_DESIGN §5/§8/§14；k6 场景工厂 + 三段式门禁）──────────────

# W3.5 最小冒烟保留（需 k6 与栈在跑）：业务压测走 perf-run 场景工厂
perf-smoke:
	k6 run tools/perf/k6_smoke.js

# k6 lib 纯函数层离线自测（node）。不进 gate/gate-full：server-gate job 不装 node
# （fail-closed 不等于制造环境依赖——先例见 web-check 注释）；进 perf-nightly 与本地验证。
perf-selfcheck:
	node tools/perf/selfcheck.mjs

# 影子租户数据档（PERF_DESIGN §6）：容器内执行，owner 通道（bootstrap 同惯例——app 角色受 RLS 限制）
PERF_TIER ?= reference
NOVA_DB_URL_OWNER ?= postgresql+psycopg://novacrm_owner:novacrm_dev_pw@postgres-primary:5432/novacrm
perf-seed:
	docker exec -e NOVA_DATABASE_URL=$(NOVA_DB_URL_OWNER) novacrm-api python scripts/seed_perf.py --tier $(PERF_TIER)
	docker exec novacrm-api python scripts/perf_manifest.py verify --tier $(PERF_TIER)

# 场景工厂执行入口（SCENARIO/STAGE ?= 覆盖；k6 优先本机、缺省 docker grafana/k6）
SCENARIO ?= b0-baseline
STAGE ?= crm
perf-run:
	bash tools/perf/run-scenario.sh $(SCENARIO) --stage $(STAGE)

# 运行级门禁判决（GATE-P 三段式：指纹→数据集→指标）。无 run 目录 = insufficient_evidence
# fail-closed（P-3 验收句：无栈环境 release-gate 不放行）。
RUN_DIR ?= $(shell ls -d var/perf/* 2>/dev/null | tail -1)
perf-gate:
	@if [ -z "$(RUN_DIR)" ]; then \
	  echo "perf-gate: FAIL —— var/perf/ 无运行产物（先 make perf-run SCENARIO=b0-baseline）；无性能证据不放行（fail-closed）"; exit 2; \
	fi
	$(PY) tools/perf/orchestrator/verify-run.py --run-dir $(RUN_DIR)

# Agent 专项（PERF_DESIGN §10）：先观测后门禁——可 FAIL 不阻断 nightly（阈值未拍板前只出数）
perf-special:
	-$(PY) -m pytest server/tests/perf -m perf -q --maxfail=3

perf-nightly: gate-full perf-selfcheck perf-seed perf-run perf-gate perf-special
	@echo "== perf-nightly: PASS（性能轨道 nightly；专项为观测口径，FAIL 不阻断）=="

# ── 环境自检与一键起摊（P1-09 / P2-06 / §7.8 / §7.9）──────────────────

# doctor：环境漂移可发现——依赖导入、端口、alembic head、schema 漂移、种子数量逐项报告
# （种子计数走 owner 通道——app 角色受 RLS 限制，无租户上下文恒 0 会误报「未灌种子」）
doctor:
	@timeout 5 bash -c 'cat < /dev/null > /dev/tcp/127.0.0.1/5432' || \
	  { echo "doctor: FAIL —— PG 127.0.0.1:5432 不可达"; exit 1; }
	@curl -sf --max-time 4 -o /dev/null http://127.0.0.1/api/v1/health || \
	  { echo "doctor: WARN —— API 经 nginx :80 不可达（compose 栈未启动？gate-full 需要）"; }
	cd server && NOVA_MIGRATION_URL=postgresql+psycopg://novacrm_owner:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  $(PY) scripts/doctor.py

# bootstrap：建表 + 三类种子全幂等（seed.py / seed_semantic.py / demo MCP server 注册）；
# 重复执行安全（ON CONFLICT/查重跳过）。迁移走 owner 通道（建表/改表需 owner）。
bootstrap:
	cd server && NOVA_MIGRATION_URL=postgresql+psycopg://novacrm_owner:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  $(PY) -m alembic -c migrations/alembic.ini upgrade head
	cd server && NOVA_DATABASE_URL=postgresql+psycopg://novacrm_owner:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  $(PY) scripts/seed.py
	cd server && NOVA_DATABASE_URL=postgresql+psycopg://novacrm_owner:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  $(PY) scripts/seed_semantic.py
	cd server && NOVA_DATABASE_URL=postgresql+psycopg://novacrm_owner:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  $(PY) scripts/seed_demo_business.py
	cd server && NOVA_DATABASE_URL=postgresql+psycopg://novacrm_owner:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  $(PY) scripts/seed_endpoints_cli.py
	@echo "== bootstrap: PASS（迁移 + 身份/性能种子 + 语义层三表 + 演示业务数据）=="

# ── 完整门禁（需要活栈）───────────────────────────────────────────────

gate-full: gate deps-check loop-engineering probe-db schema-check gov-baseline db-tests golden rag-gate gate-e2e stream-e2e
	@if [ "$(NOVA_PERF_GATE)" = "1" ]; then $(MAKE) --no-print-directory perf-gate; \
	  else echo "gate-full: perf-gate 跳过（显式开关 NOVA_PERF_GATE=1 开启——需 k6 容器与影子租户就绪，PERF_DESIGN §8.3 可选段）"; fi
	@echo "== gate-full: PASS =="

# 发布前评测门禁（G1 记录 + 资产严格 lint）：
# - eval-assets-strict：占位/重复/未接 runner 全部升级为红（不得靠空壳用例宣称覆盖）
# - redteam-record：把 G1 红线结论与 run_envelope 写入 ai_eval_gate（结论永久保留）
eval-assets-strict:
	cd server && $(PY) scripts/check_eval_assets.py --strict

redteam-record:
	cd server && NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  $(PY) scripts/run_redteam.py --record-gate G1

release-gate: gate-full eval-assets-strict redteam-record perf-gate
	@echo "== release-gate: PASS（仍须按 AI_EVAL §13 跑 G2/G3/G4 证据链；性能证据 = GATE-P 判决件 var/perf/<run_id>/gate_decision.json）=="

# ── 评测闭环运维入口（AI_EVAL §5.2/§7.3/§7.5/§6.7）────────────────────────
# judge 校准状态（无工件/κ<0.6 时 exit 1；发布前必须 eligible）
eval-judge-check:
	cd server && $(PY) scripts/eval_judge.py check --rubric quality.general \
	  --artifact ai/evals/calibrations/quality.general.json --require-eligible

# G3 发布门禁（需已批准 baseline；--record 写 ai_eval_gate）
EVAL_BASELINE ?= ai/evals/baselines/g3_quality.json
EVAL_REPORT ?= var/nightly_report_latest.json
g3-gate:
	cd server && $(PY) scripts/eval_gate.py g3 --baseline $(EVAL_BASELINE) \
	  --report $(EVAL_REPORT) --evidence-tier production --record

# G4 灰度判定（7 天滚动指标）
EVAL_G4_METRICS ?= var/g4_metrics_7d.json
# 指标采集（真实表 → var/g4_metrics_7d.json；window_days 不足即 exit 1）
# 用法：make g4-collect NOVA_TENANT_ID=<租户ID>
g4-collect:
	cd server && $(PY) scripts/g4_collect.py --tenant $(NOVA_TENANT_ID) --out ../$(EVAL_G4_METRICS)
g4-gate:
	cd server && $(PY) scripts/eval_gate.py g4 --baseline $(EVAL_BASELINE) \
	  --metrics $(EVAL_G4_METRICS) --evidence-tier production --record

# runner 转默认门禁（阶段 3.6）：shadow 样本量 / 不劣于 legacy / G4 pass / 平台默认开
# 任一不满足即 exit 1——转默认不再靠人读报告（平台默认开只能走 Alembic 数据迁移）
# 用法：make runner-default-gate NOVA_TENANT_ID=<租户ID>（影子表按租户 RLS）
NOVA_TENANT_ID ?= 0
# ALLOW_SMOKE=1：用户授权的低证据通道（读 var/g4_decision.json，不写 ai_eval_gate）
runner-default-gate:
	cd server && NOVA_TENANT_ID=$(NOVA_TENANT_ID) $(PY) scripts/check_runner_default_gate.py $(if $(ALLOW_SMOKE),--allow-smoke,)

# Effect 七断言（需 PG；RUN_ID/PRINCIPALS 由调用方给）
RUN_ID ?= 0
PRINCIPALS ?= u:0
eval-effect:
	cd server && $(PY) scripts/eval_effect.py --run-id $(RUN_ID) \
	  --allowed-principals "$(PRINCIPALS)" --production-db

# Langfuse 同步一致性（需平台；离线用 static-checks 的 --dry-run）
eval-langfuse-check:
	cd server && $(PY) scripts/sync_langfuse_eval.py --check

# 指标日报（PG + CSV）
EVAL_DAY ?= 2026-12-07
EVAL_ENV ?= prod
eval-metrics:
	cd server && $(PY) scripts/export_eval_metrics.py --day $(EVAL_DAY) --env $(EVAL_ENV) \
	  --write-db --csv

# 红线复核签字状态（第二人签字由人执行：scripts/eval_review.py sign）
eval-review-status:
	cd server && $(PY) scripts/eval_review.py status

# P2-06：依赖导入自检（运行 venv 与 requirements.txt 漂移 → 门禁红而非运行时 500）
deps-check:
	cd server && $(PY) scripts/check_deps.py

probe-db:
	@timeout 5 bash -c 'cat < /dev/null > /dev/tcp/127.0.0.1/5432' || \
	  { echo "gate-full: FAIL —— 数据库 127.0.0.1:5432 不可达（compose 栈未启动？）"; exit 1; }

gov-baseline:
	cd server && NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  $(PY) scripts/governance_baseline.py

db-tests:
	cd server && NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  $(PY) -m pytest -m db -q

golden:
	@curl -sf --max-time 4 --noproxy '*' -H "Authorization: Bearer $(RAG_LLM_KEY)" \
	  http://172.30.0.1:8088/v1/models > /dev/null || \
	  { echo "golden: FAIL —— 开发档模型 172.30.0.1:8088 不在线（G1 的 golden 需真模型；llama-server 绑定 docker 网关 IP）"; exit 1; }
	# httpx 不认 172.30.* 形式的 NO_PROXY 前缀通配（那是 curl 语法）——显式清空代理变量，
	# 本地模型直连（与 GATE-0 出站默认拒绝不冲突：本段只访问宿主机内地址）。
	cd server && env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy -u ALL_PROXY -u all_proxy \
	  NOVA_EVAL_MODE=1 \
	  NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  NOVA_LLM_LOCAL_URL=http://172.30.0.1:8088/v1 NOVA_LLM_LOCAL_KEY=$(RAG_LLM_KEY) \
	  $(PY) scripts/eval_capture.py

gate-e2e:
	@curl -sf --max-time 4 -o /dev/null http://127.0.0.1/healthz || \
	  { echo "gate-e2e: FAIL —— API 经 nginx :80 不可达（compose 栈未启动？）"; exit 1; }
	$(PY) tools/e2e/gate_e2e_test.py

# RAG 质量门禁（AI_KB_DESIGN §8.2）：Recall@8 ≥0.85、引用正确率 ≥0.95（fail-closed）。
# 真模型前置：主模型 8088 + reranker 8090 都必须在线，rerank 降级即判失败（不伪造通过）。
rag-gate:
	@curl -sf --max-time 4 --noproxy '*' -H "Authorization: Bearer $(RAG_LLM_KEY)" \
	  http://172.30.0.1:8088/v1/models > /dev/null || \
	  { echo "rag-gate: FAIL —— 主模型 172.30.0.1:8088 不在线（llama-server）"; exit 1; }
	@curl -sf --max-time 4 --noproxy '*' -H "Authorization: Bearer $(RAG_RERANK_KEY)" \
	  http://172.30.0.1:8090/health > /dev/null || \
	  { echo "rag-gate: FAIL —— reranker 172.30.0.1:8090 不在线（rerank_degraded 不得伪造通过）"; exit 1; }
	cd server && env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy -u ALL_PROXY -u all_proxy \
	  NOVA_EVAL_MODE=1 \
	  NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  NOVA_EMBED_MODEL_PATH=$(RAG_EMBED_MODEL_PATH) \
	  NOVA_LLM_LOCAL_URL=http://172.30.0.1:8088/v1 NOVA_LLM_LOCAL_KEY=$(RAG_LLM_KEY) \
	  NOVA_RERANK_URL=http://172.30.0.1:8090 NOVA_RERANK_KEY=$(RAG_RERANK_KEY) \
	  $(PY) scripts/rag_gate.py --min-recall 0.85 --min-citation 0.95

# Agentic RAG golden（V3-P0-1）：多跳 recall / 引用 / 拒答 / 空间覆盖；与 rag-gate 同前置。
agentic-rag-eval:
	@curl -sf --max-time 4 --noproxy '*' -H "Authorization: Bearer $(RAG_LLM_KEY)" \
	  http://172.30.0.1:8088/v1/models > /dev/null || \
	  { echo "agentic-rag-eval: FAIL —— 主模型 172.30.0.1:8088 不在线（llama-server）"; exit 1; }
	@curl -sf --max-time 4 --noproxy '*' -H "Authorization: Bearer $(RAG_RERANK_KEY)" \
	  http://172.30.0.1:8090/health > /dev/null || \
	  { echo "agentic-rag-eval: FAIL —— reranker 172.30.0.1:8090 不在线"; exit 1; }
	cd server && env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy -u ALL_PROXY -u all_proxy \
	  NOVA_EVAL_MODE=1 \
	  NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  NOVA_EMBED_MODEL_PATH=$(RAG_EMBED_MODEL_PATH) \
	  NOVA_LLM_LOCAL_URL=http://172.30.0.1:8088/v1 NOVA_LLM_LOCAL_KEY=$(RAG_LLM_KEY) \
	  NOVA_RERANK_URL=http://172.30.0.1:8090 NOVA_RERANK_KEY=$(RAG_RERANK_KEY) \
	  $(PY) scripts/eval_agentic_rag.py --tenant 0

stream-e2e:
	$(PY) tools/e2e/stream_e2e_test.py

# 轨迹评测（V3-P0-4）：从 agent_runs.tool_calls 聚合过程指标；无数据 = SKIP 不伪造通过。
trajectory-eval:
	cd server && NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  $(PY) scripts/eval_trajectory.py --tenant $(TRAJECTORY_TENANT) --days 7

nightly: gate-full
	@mkdir -p server/reports && ts=$$(date +%Y%m%d_%H%M%S) && \
	  cd server && NOVA_EVAL_MODE=1 NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  NOVA_LLM_LOCAL_URL=http://172.30.0.1:8088/v1 NOVA_LLM_LOCAL_KEY=$(RAG_LLM_KEY) $(PY) scripts/eval_capture.py \
	  > reports/nightly_golden_$${ts}.txt && \
	  echo "== nightly: golden 报告 → server/reports/nightly_golden_$${ts}.txt（可入库举证；gate2_evidence G2-4 读取）=="
	@$(MAKE) trajectory-eval
