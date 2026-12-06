"""记忆检索效果评测（P2-1）：在影子租户 0 播种软知识 → 查询 → 断言 top-2 命中 → 清理。

覆盖：语义召回（同义改写）、时间/沟通偏好、决策链。不调用 LLM，只验证检索链路
（混合相似度 + rerank + 权限预过滤）。运行环境写 tenant_id=0，结束后删除种子数据与审计行。
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from infra.db import tenant_session  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.crm.models import CrmCustomer  # noqa: E402
from modules.identity.service import PrincipalContext  # noqa: E402
from modules.memory.service import commit_candidates, search  # noqa: E402

TENANT = 0
ACCURACY_LINE = 0.8
SEEDS = [
    ("客户偏好装配式钢结构方案，希望采用BIM协同", "装配式钢结构"),
    ("业主明确表示晚上八点后不要打电话，周末不发工作消息", "晚上八点"),
    ("客户内部决策需经集团投委会，一般每月中旬开会", "每月中旬"),
    ("客户更在意工期而不是最低成本，希望配合穿插施工", "工期"),
]
CASES = [
    ("客户偏好钢结构", "装配式钢结构"),
    ("什么时候不要联系客户", "晚上八点"),
    ("决策什么时候能定", "每月中旬"),
    ("客户最看重什么", "工期"),
]


async def main() -> int:
    cid = new_id()
    p = PrincipalContext(user_id=0, sid="eval", tenant_id=TENANT, membership_id=0, data_scope=3,
                         caller_tokens=[f"p:t:{TENANT}", "p:m:0", "p:u:0", "p:x", "p:o:0", "p:c:0"],
                         realname="eval")
    hit = 0
    async with tenant_session(TENANT) as session:
        try:
            session.add(CrmCustomer(id=cid, tenant_id=TENANT, customer_code=f"EVAL-{cid}",
                                    customer_name="记忆检索评测客户"))
            await session.flush()
            for value, _ in SEEDS:
                await commit_candidates(
                    session, p=p, run_id=None, author_agent="member",
                    sources=[{"text": value}], source_taint=0,
                    candidates=[{"mem_key": "customer.preference", "value_text": value,
                                 "evidence": [value[:60]], "anchor_refs": [{"type": "customer", "id": str(cid)}]}])
            await session.commit()
            for query, want in CASES:
                items = await search(session, p=p, anchors=[{"type": "customer", "id": str(cid)}],
                                     query=query, k=3, include_user=False)
                top = [str(i.get("value_text") or "") for i in items[:2]]
                ok = any(want in t for t in top)
                hit += 1 if ok else 0
                print(json.dumps({"query": query, "want": want, "ok": ok, "top2": top}, ensure_ascii=False))
        finally:
            ids = (await session.execute(text(
                "SELECT id FROM agent_memory WHERE tenant_id = :t AND anchor_refs @> CAST(:n AS jsonb)"),
                {"t": TENANT, "n": json.dumps([{"type": "customer", "id": str(cid)}])})).scalars().all()
            await session.execute(text("DELETE FROM agent_memory WHERE tenant_id = :t AND id = ANY(:ids)"),
                                  {"t": TENANT, "ids": [int(i) for i in ids]})
            if ids:
                await session.execute(text(
                    "DELETE FROM sys_audit_log WHERE tenant_id = :t AND target_type = 'agent_memory' "
                    "AND target_id = ANY(:ids)"), {"t": TENANT, "ids": [str(i) for i in ids]})
            await session.execute(text("DELETE FROM crm_customer WHERE tenant_id = :t AND id = :i"),
                                  {"t": TENANT, "i": cid})
            await session.commit()
    acc = hit / len(CASES)
    print(f"记忆检索命中率: {acc:.2f}（{hit}/{len(CASES)}）  验收线: ≥{ACCURACY_LINE}")
    return 0 if acc >= ACCURACY_LINE else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
