"""V3 P1/P2 DB 集成：记忆关系图、知识图谱索引、MCP 授权。"""
from __future__ import annotations

import pytest
from sqlalchemy import text

pytestmark = [pytest.mark.db, pytest.mark.asyncio]


async def test_memory_graph_roundtrip(db_ready):
    from infra.db import tenant_session
    from infra.snowflake import new_id
    from modules.memory import graph

    tid = 934100
    async with tenant_session(tid) as s:
        out = await graph.upsert_edge(s, tid, from_type="customer", from_id="c1",
                                      relation="decision_maker_of", to_type="contact", to_id="p1",
                                      actor=(1, "tester"))
        assert out["created"] is True
        again = await graph.upsert_edge(s, tid, from_type="customer", from_id="c1",
                                        relation="decision_maker_of", to_type="contact", to_id="p1",
                                        actor=(1, "tester"))
        assert again["created"] is False
        edges = await graph.list_edges(s, tid, anchor_type="customer", anchor_id="c1")
        assert len(edges) == 1 and edges[0]["relation"] == "decision_maker_of"
        nbrs = await graph.neighbors(s, tid, [{"type": "customer", "id": "c1"}])
        assert nbrs and nbrs[0]["id"] == "p1"
        ok = await graph.invalidate_edge(s, tid, int(edges[0]["id"]), (1, "tester"))
        assert ok is True
        await s.commit()


async def test_kb_graph_index_and_expand(db_ready):
    from infra.db import tenant_session
    from infra.snowflake import new_id
    from modules.kb import graph
    from modules.kb.models import KbChunk

    tid = 934200
    doc_id = new_id()
    async with tenant_session(tid) as s:
        s.add(KbChunk(id=new_id(), tenant_id=tid, doc_id=doc_id, doc_version=1, seq=1,
                      text="招标文件要求《安全生产许可证》，杭州湾建设集团有限公司参与幕墙工程。",
                      source_trust="tenant_authored"))
        await s.flush()
        out = await graph.index_chunks(s, tid, doc_id=doc_id, actor=(1, "tester"))
        assert out["scanned"] == 1 and out["edges"] >= 1
        edges = await graph.list_edges(s, tid, doc_id=doc_id)
        assert edges
        nbrs = await graph.expand_from_hits(
            s, tid, [{"quote": "招标文件要求《安全生产许可证》"}], limit=4)
        assert nbrs
        await s.commit()


async def test_mcp_consent_and_revoke(db_ready):
    from infra.db import tenant_session
    from infra.snowflake import new_id
    from modules.mcp import service as mcp

    tid = 934300
    sid = new_id()
    async with tenant_session(tid) as s:
        await s.execute(text(
            "INSERT INTO ai_mcp_server (id, name, endpoint_url, transport, fingerprint_sha256, "
            "scope, allowed_tools, status, reviewer_id) "
            "VALUES (:id, 'test-mcp', 'http://127.0.0.1:9/mcp', 'streamable_http', :fp, "
            "ARRAY['tools'], ARRAY['company_info'], 'approved', 0)"),
            {"id": sid, "fp": "0" * 64})
        out = await mcp.consent(s, tid, 1, int(sid), ["tools"], ["company_info"])
        assert out["granted"] is True
        servers = await mcp.list_servers(s, tid)
        assert any(x["id"] == sid and x["granted"] for x in servers)
        # 越权/未预审工具 → 拒
        with pytest.raises(mcp.McpGrantError):
            await mcp.consent(s, tid, 1, int(sid), ["tools"], ["shell"])
        revoked = await mcp.revoke(s, tid, int(sid))
        assert revoked["revoked"] is True
        await s.commit()
        await s.execute(text("DELETE FROM ai_mcp_server WHERE id = :id"), {"id": sid})
        await s.commit()
