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
PY := $(CURDIR)/server/.venv/bin/python

.PHONY: gate static-checks unit-tests gate-full golden gate-e2e loop-engineering nightly

gate: static-checks unit-tests
	@echo "== gate: PASS（静态机检 + 单测；完整门禁跑 make gate-full）=="

static-checks:
	cd server && $(PY) scripts/run_redteam.py            # B-R08 红线 authz 组(离线确定性;〔E23〕规模随复核增长)
	cd server && $(PY) scripts/check_architecture.py
	cd server && $(PY) scripts/check_contracts.py
	cd server && $(PY) scripts/check_manifest.py
	cd server && $(PY) scripts/check_undefined_names.py

loop-engineering:
	$(PY) tools/e2e/gate_loop_engineering_test.py        # LE-P1-1 六要素判定(Trigger/Context/Authority/Verifier/Stop/Write-back)

unit-tests:
	cd server && $(PY) -m pytest -m "not db" -q

# ── 完整门禁（需要活栈）───────────────────────────────────────────────

gate-full: gate loop-engineering probe-db gov-baseline db-tests golden gate-e2e stream-e2e
	@echo "== gate-full: PASS =="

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
	@curl -sf --max-time 4 --noproxy '*' http://172.30.0.1:8088/v1/models > /dev/null || \
	  { echo "golden: FAIL —— 开发档模型 172.30.0.1:8088 不在线（G1 的 golden 需真模型；llama-server 绑定 docker 网关 IP）"; exit 1; }
	# httpx 不认 172.30.* 形式的 NO_PROXY 前缀通配（那是 curl 语法）——显式清空代理变量，
	# 本地模型直连（与 GATE-0 出站默认拒绝不冲突：本段只访问宿主机内地址）。
	cd server && env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy -u ALL_PROXY -u all_proxy \
	  NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  NOVA_LLM_LOCAL_URL=http://172.30.0.1:8088/v1 $(PY) scripts/eval_capture.py

gate-e2e:
	@curl -sf --max-time 4 -o /dev/null http://127.0.0.1/healthz || \
	  { echo "gate-e2e: FAIL —— API 经 nginx :80 不可达（compose 栈未启动？）"; exit 1; }
	$(PY) tools/e2e/gate_e2e_test.py

stream-e2e:
	$(PY) tools/e2e/stream_e2e_test.py

nightly: gate-full
	@mkdir -p var && ts=$$(date +%Y%m%d_%H%M%S) && \
	  cd server && NOVA_DATABASE_URL=postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm \
	  NOVA_LLM_LOCAL_URL=http://172.30.0.1:8088/v1 $(PY) scripts/eval_capture.py \
	  > ../var/nightly_golden_$${ts}.txt && \
	  echo "== nightly: golden 报告 → var/nightly_golden_$${ts}.txt =="
