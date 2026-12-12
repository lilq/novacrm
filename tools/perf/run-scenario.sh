#!/usr/bin/env bash
# 压测执行入口（PERF_DESIGN §5.1 run-scenario.sh；Makefile perf-run 调此脚本）。
# 用法：run-scenario.sh <scenario> [--stage <stage>]
#   scenario: b0-baseline | calib | c1-capacity | s1-soak | e1-spike | e2-multiturn
#   stage:    crm | ai-copilot | ai-kb | ai-nl2sql | bid
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$SCRIPT_DIR/orchestrator/run-isolated.sh" "$@"
