# NovaCRM 门禁入口（A-01，实施路线 v1.2 §3.1）
#
# 分级（fail-closed：环境不满足即红，不静默跳过）：
#   make gate        本地快速门禁 = 4 个静态机检脚本 + check_undefined_names + pytest 单测（-m "not db"）
#   make gate-full   完整门禁   = gate + 治理列断言 + pytest -m db（RLS 双租户）+ golden + gate E2E
#                    前置：compose 栈在跑（PG 已映射 127.0.0.1:5432、API 经 nginx :80、模型 :8088）
#   make nightly     gate-full + golden 报告落盘（var/nightly_golden_<ts>.txt）
#
# Woodpecker 接入前，红线的阻断以本入口为准（提交前人工执行 make gate）；
# .woodpecker.yml 为接入后的同一门禁（结构对齐本文件的三段）。
# P2-06：PY 支持 ?= 环境覆盖（make gate PY=$HOME/other-venv/bin/python）；
# 默认 server/.venv 不存在时给出明确指引而非 python not found（环境漂移可发现）。
PY ?= $(CURDIR)/server/.venv/bin/python
ifeq ($(wildcard $(PY)),)
  $(error 指定的 Python 不存在：$(PY) —— 先建 server/.venv（pip install -r server/requirements.txt）或 make <target> PY=<venv-python> 覆盖)
endif

.PHONY: gate static-checks schema-check unit-tests gate-full golden gate-e2e loop-engineering nightly doctor bootstrap rag-gate agentic-rag-eval trajectory-eval

# 本地模型与 reranker 联调凭据（可用环境覆盖；生产档由 .env/密钥管理注入）
RAG_LLM_KEY ?= nova-dev-local-key
RAG_RERANK_KEY ?= nova-dev-rerank-key
RAG_EMBED_MODEL_PATH ?= /home/lileiqiang/models/Qwen/Qwen3-Embedding-0.6B
# 轨迹评测租户（0 = 评测租户；试点租户可按需覆盖）
TRAJECTORY_TENANT ?= 0

gate: static-checks unit-tests
	@echo "== gate: PASS（静态机检 + 单测；完整门禁跑 make gate-full）=="

static-checks:
	cd server && $(PY) scripts/run_redteam.py            # B-R08 红线 authz 组(离线确定性;〔E23〕规模随复核增长)
	cd server && $(PY) scripts/check_architecture.py
	cd server && $(PY) scripts/check_contracts.py
	cd server && $(PY) scripts/check_manifest.py
	cd server && $(PY) scripts/check_undefined_names.py
	cd server && $(PY) scripts/check_component_parity.py  # C-R10 双端 aiui 导出集合 1:1（P1-05 机检）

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
	@echo "== gate-full: PASS =="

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
	@mkdir -p server/var && ts=$$(date +%Y%m%d_%H%M%S) && \
	  cd server && NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  NOVA_LLM_LOCAL_URL=http://172.30.0.1:8088/v1 NOVA_LLM_LOCAL_KEY=$(RAG_LLM_KEY) $(PY) scripts/eval_capture.py \
	  > var/nightly_golden_$${ts}.txt && \
	  echo "== nightly: golden 报告 → server/var/nightly_golden_$${ts}.txt（gate2_evidence G2-4 读取）=="
	@$(MAKE) trajectory-eval
