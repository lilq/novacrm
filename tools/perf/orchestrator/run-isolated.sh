#!/usr/bin/env bash
# 运行隔离编排（PERF_DESIGN §9.1〔P10〕）。
# 每次压测创建独立 run_id 目录：manifest.json + k6 stdout（judgements.jsonl）+ summary 双格式
# + hashes.sha256 产物哈希；禁止向 run 目录外写文件（k6 cwd = run 目录）。
# k6 载体：优先本机 k6，否则 docker grafana/k6 加入 novacrm_internal 网络。
# 用法：orchestrator/run-isolated.sh <scenario> [--stage crm|ai-copilot|ai-kb|ai-nl2sql|bid]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
RUNS_ROOT="${NOVA_PERF_RUNS_DIR:-$REPO_ROOT/var/perf}"
SCENARIO="${1:?用法: run-isolated.sh <scenario> [--stage ...]}"
shift || true
STAGE="${PERF_STAGE:-crm}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --stage) STAGE="$2"; shift 2 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

TS="$(date +%Y%m%d-%H%M%S)"
RUN_ID="${TS}-$(head -c4 /dev/urandom | od -An -tx1 | tr -d ' \n')"
RUN_DIR="$RUNS_ROOT/$RUN_ID"
mkdir -p "$RUN_DIR"

# 影子租户账号按数据档派生（seed_perf.py 保证每档 perf-<tier>@nova.cn 存在）
export PERF_DATASET_TIER="${PERF_DATASET_TIER:-reference}"
export PERF_EMAIL="${PERF_EMAIL:-perf-${PERF_DATASET_TIER}@nova.cn}"
export PERF_PASSWORD="${PERF_PASSWORD:-PerfPass1234}"

# 1) 版本指纹探活（PERF_DESIGN §5.1/§9.1：先证「测的是哪一版」，产物记 manifest）
FP='{"version":null,"git_sha":null,"reachable":false}'
if command -v docker >/dev/null 2>&1; then
  FP="$(docker run --rm --network novacrm_internal curlimages/curl:latest -s -m 5 \
        "http://api:8000/api/v1/health" 2>/dev/null || echo "$FP")"
fi
FP_VERSION="$(echo "$FP" | python3 -c 'import json,sys; d=json.load(sys.stdin).get("data") or {}; print(d.get("version") or "")' 2>/dev/null || true)"
FP_GIT_SHA="$(echo "$FP" | python3 -c 'import json,sys; d=json.load(sys.stdin).get("data") or {}; print(d.get("git_sha") or "")' 2>/dev/null || true)"
if [[ -z "$FP_GIT_SHA" ]]; then
  echo "FAIL: /health 指纹探活不可达（栈未启动？k6 网络不通？）——压测前必须确认「测的是哪一版」" >&2
  exit 2
fi

# 2) manifest（触发人/场景/数据档/指纹/真实 PID——PERF_DESIGN §9.1）
export NOVA_PERF_RUN_ID="$RUN_ID"
export NOVA_VERSION="$FP_VERSION"
export NOVA_GIT_SHA="$FP_GIT_SHA"
export PERF_STAGE="$STAGE"
# planned_measured_seconds = Goodput 分母（各场景默认时长的唯一事实源；env 覆盖同步生效）
case "$SCENARIO" in
  b0-baseline) MEAS_S="${NOVA_B0_MEAS_S:-60}" ;;
  c1-capacity) MEAS_S=$(( 5 * ${NOVA_C1_STEP_S:-30} )) ;;
  s1-soak)     MEAS_S="${NOVA_S1_S:-240}" ;;
  e1-spike)    MEAS_S=135 ;;
  e2-multiturn) MEAS_S="${NOVA_E2_S:-120}" ;;
  calib)       MEAS_S="${NOVA_CALIB_ITERS:-10}" ;;
  *)           MEAS_S="" ;;
esac
cat > "$RUN_DIR/manifest.json" <<MANIFEST
{
  "run_id": "$RUN_ID",
  "scenario": "$SCENARIO",
  "stage": "$STAGE",
  "dataset_tier": "${PERF_DATASET_TIER:-reference}",
  "version_fingerprint": {"version": "$FP_VERSION", "git_sha": "$FP_GIT_SHA"},
  "started_at": "$(date -Iseconds)",
  "triggered_by": "${USER:-unknown}",
  "planned_measured_seconds": ${MEAS_S:-null}
}
MANIFEST

# 3) 执行（stdout 全量落盘；EMIT_JUDGEMENT 行即逐笔判定通道）
cd "$RUN_DIR"
echo "== run $RUN_ID scenario=$SCENARIO stage=$STAGE fingerprint=$FP_GIT_SHA =="
# k6 阈值红 → 退出码非零：记录但**不阻断产物生成**——判定权在 verify-run.py（三段式），
# k6 侧 threshold 只是信号不是判决（判据与判决分离，PERF_DESIGN §9.2）
K6_EXIT=0
if command -v k6 >/dev/null 2>&1; then
  k6 run "$REPO_ROOT/tools/perf/scenarios/$SCENARIO.js" 2>&1 | tee k6-stdout.log || K6_EXIT=$?
else
  docker run --rm --network novacrm_internal \
    -e BASE="http://api:8000/api/v1" -e WS_BASE="ws://api:8000/ws" \
    -e NOVA_PERF_RUN_ID -e NOVA_VERSION -e NOVA_GIT_SHA -e PERF_STAGE \
    -e PERF_DATASET_TIER -e PERF_EMAIL -e PERF_PASSWORD \
    ${NOVA_B0_RATE:+-e NOVA_B0_RATE} ${NOVA_B0_WARM_S:+-e NOVA_B0_WARM_S} ${NOVA_B0_MEAS_S:+-e NOVA_B0_MEAS_S} \
    ${NOVA_C1_STEP_S:+-e NOVA_C1_STEP_S} ${NOVA_S1_RATE:+-e NOVA_S1_RATE} ${NOVA_S1_S:+-e NOVA_S1_S} \
    ${NOVA_E1_BASE:+-e NOVA_E1_BASE} ${NOVA_E1_SPIKE:+-e NOVA_E1_SPIKE} ${NOVA_E2_TURNS:+-e NOVA_E2_TURNS} \
    ${NOVA_CALIB_ITERS:+-e NOVA_CALIB_ITERS} ${NOVA_CALIB_SLEEP_S:+-e NOVA_CALIB_SLEEP_S} \
    ${NOVA_CRM_WRITE_RATIO:+-e NOVA_CRM_WRITE_RATIO} ${NOVA_BID_WRITE_RATIO:+-e NOVA_BID_WRITE_RATIO} \
    -v "$REPO_ROOT:/repo:ro" -v "$RUN_DIR:/work" -w /work \
    -u "$(id -u):$(id -g)" \
    grafana/k6:latest run "/repo/tools/perf/scenarios/$SCENARIO.js" 2>&1 | tee k6-stdout.log || K6_EXIT=$?
fi
echo "$K6_EXIT" > k6_exit

# 4) 产物哈希（先证产物完整性，再做判定——PERF_DESIGN §9.2 判定顺序即语义）
cd "$RUN_DIR" && find . -maxdepth 1 -type f ! -name hashes.sha256 -print0 \
  | sort -z | xargs -0 sha256sum > hashes.sha256
echo "run dir: $RUN_DIR"
echo "下一步门禁判决：python tools/perf/orchestrator/verify-run.py --run-dir $RUN_DIR"
