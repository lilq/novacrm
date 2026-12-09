#!/usr/bin/env bash
# I0 业务演示脚本（BUILD_ITERATIONS §2 DoD-1：3–5 分钟跑通业务闭环）
# 演示路径：登录 → 建线索 → 立项（一个事务生成客户+联系人+商机）→ 跟进 → 任务 → 审计可见
set -euo pipefail
BASE="${BASE:-http://127.0.0.1/api/v1}"
# 演示数据加时间戳后缀：撞单校验（客户唯一）下保证脚本可重复执行
SUFFIX=$(date +%m%d%H%M%S)

step() { echo; echo "===== $1 ====="; }

step "1. 管理员登录（demo@nova.cn / Demo1234）"
LOGIN=$(curl -sS -X POST "$BASE/auth/login" -H "Content-Type: application/json" \
  -d '{"email":"demo@nova.cn","password":"Demo1234"}')
TOKEN=$(echo "$LOGIN" | python3 -c "import json,sys; print(json.load(sys.stdin)['data']['access_token'])")
TID=$(echo "$LOGIN" | python3 -c "import json,sys; print(json.load(sys.stdin)['data']['tenants'][0]['id'])")
echo "tenant_id=$TID  token=…${TOKEN: -12}"

step "2. 建线索（含手机号 → 三列制加密存储）"
LEAD=$(curl -sS -X POST "$BASE/leads" -H "Authorization: Bearer $TOKEN" -H "X-Tenant-Id: $TID" \
  -H "Content-Type: application/json" \
  -d '{"project_name":"智汇科创园研发中心二期-'"$SUFFIX"'","contact_name":"李工","contact_mobile":"13855556666","tender_code":"BJY-2026-'"$SUFFIX"'","source_type":5,"intent_amount":12000000}')
LID=$(echo "$LEAD" | python3 -c "import json,sys; print(json.load(sys.stdin)['data']['id'])")
echo "$LEAD" | python3 -c "import json,sys; d=json.load(sys.stdin)['data']; print('线索', d['id'], '| 手机掩码:', d['contact_mobile_mask'])"

step "3. 立项（一个事务生成 客户+联系人+商机，并回填链路）"
EST=$(curl -sS -X POST "$BASE/leads/$LID/establish" -H "Authorization: Bearer $TOKEN" -H "X-Tenant-Id: $TID" \
  -H "Content-Type: application/json" -d '{"customer_name":"智汇科创园开发有限公司-'"$SUFFIX"'"}')
echo "$EST" | python3 -m json.tool | head -18

step "4. 记跟进 + 建任务"
OPPID=$(echo "$EST" | python3 -c "import json,sys; print(json.load(sys.stdin)['data']['opportunity']['id'])")
curl -sS -X POST "$BASE/activities" -H "Authorization: Bearer $TOKEN" -H "X-Tenant-Id: $TID" \
  -H "Content-Type: application/json" \
  -d "{\"activity_type\":3,\"activity_type_id\":$OPPID,\"content\":\"现场踏勘完成，业主关注工期与造价\"}" | python3 -c "import json,sys; print('跟进:', json.load(sys.stdin)['code'])"
curl -sS -X POST "$BASE/tasks" -H "Authorization: Bearer $TOKEN" -H "X-Tenant-Id: $TID" \
  -H "Content-Type: application/json" \
  -d '{"title":"编制资格预审文件","deadline":"2026-12-01T10:00:00Z"}' | python3 -c "import json,sys; print('任务:', json.load(sys.stdin)['code'])"

step "5. 审计可见（P54）"
curl -sS "$BASE/audit/logs?page_size=6" -H "Authorization: Bearer $TOKEN" -H "X-Tenant-Id: $TID" \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print('审计 total:', d['total']); [print('  ', x['action'], x['target_type']) for x in d['data']]"

step "6. 规则引擎照常运行（AI 全关，actor_type=rule）——在 worker 容器触发"
RULES_SNIPPET="
import asyncio, rules
from infra.db import tenant_session
from rules.engine import run_all_rules

async def main():
    async with tenant_session($TID) as session:
        for r in await run_all_rules(session, $TID):
            print('  规则', r.rule_code, 'affected=', r.affected, 'ok=', r.ok)

asyncio.run(main())
"
if command -v docker >/dev/null 2>&1 && docker ps --format '{{.Names}}' 2>/dev/null | grep -q '^novacrm-worker$'; then
  docker exec novacrm-worker python -c "$RULES_SNIPPET"
else
  # 本机原生部署（无 Docker）：server/.venv 直连本地 PG 跑同一段规则引擎逻辑
  (cd "$(dirname "$0")/../server" \
    && PY=./.venv/bin/python; [ -x "$PY" ] || PY=python \
    ; NOVA_ROLE=worker "$PY" -c "$RULES_SNIPPET")
fi

step "演示完成 ✔  浏览器访问 http://127.0.0.1 （demo@nova.cn / Demo1234）"
