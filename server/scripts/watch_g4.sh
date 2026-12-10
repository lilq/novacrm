#!/usr/bin/env bash
# G4 7 天窗口守护（阶段 3.3）：每小时采集一次指标；窗口与样本量达标后自动跑 G4 门禁。
#
# 为什么需要：转正的最后一环是「真实运行满 7 天」，靠人记着不现实。本脚本把等待自动化：
#   - 每次采集都会更新 var/g4_metrics_7d.json（window_days 随之增长）
#   - 一旦 window_days>=7 且 sample_size>=50，自动执行 `make g4-gate`
#   - g4-gate 落 pass 后，`make runner-default-gate` 才可能 4/4
#
# 挂 cron（每小时一次）：
#   0 * * * * /home/lileiqiang/dev/Projects/business/novacrm/server/scripts/watch_g4.sh >> \
#       /home/lileiqiang/dev/Projects/business/novacrm/var/g4_watch.log 2>&1
#
# 也可用 systemd user timer。注意：需要后端在线（本机 uvicorn/lama-server 与 compose 的 PG）。
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="$REPO/server/.venv/bin/python"
TENANT="${NOVA_TENANT_ID:-406135083179896832}"
METRICS="$REPO/var/g4_metrics_7d.json"
LOG_PREFIX="[$(date -u +%Y-%m-%dT%H:%M:%SZ)]"

cd "$REPO" || exit 1

# 仓库根的 .env 指向 compose 主机名（postgres-primary）；本机直连需显式覆盖为 127.0.0.1。
# （直接在 server/ 下跑脚本时 pydantic 的默认值就是 localhost，这里 cd 到根会读到 .env）
export NOVA_DATABASE_URL="${NOVA_DATABASE_URL:-postgresql+psycopg://novacrm_app:novacrm_dev_pw@127.0.0.1:5432/novacrm}"

echo "$LOG_PREFIX 采集 G4 指标 (tenant=$TENANT)"
if ! "$PY" server/scripts/g4_collect.py --tenant "$TENANT" --out "$METRICS"; then
  echo "$LOG_PREFIX 窗口未满 7 天（exit 1），继续等待"
  exit 0
fi

# 窗口达标：跑门禁并留证
echo "$LOG_PREFIX 窗口达标，执行 make g4-gate"
if make g4-gate; then
  echo "$LOG_PREFIX G4 PASS，复查转默认门禁"
  make runner-default-gate NOVA_TENANT_ID="$TENANT" || true
else
  echo "$LOG_PREFIX G4 未通过（可能缺 G3 基线或指标超阈值），需人工处理"
fi
