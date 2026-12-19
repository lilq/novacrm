"""CC20 草稿工作区单测：前缀隔离、提升复制与 TTL 清理（monkeypatch storage）。"""
from __future__ import annotations

import asyncio
import time

from ai.runlog.artifacts import store_artifact
from infra import workspace
from infra.workspace import (bid_draft_name, bid_draft_prefix, latest_draft,
                             pointer_is_workspace, report_draft_name, workspace_prefix)


def test_workspace_prefix_contains_tenant_and_run():
    assert workspace_prefix(7, 99) == "workspace/7/99/"
    assert pointer_is_workspace("workspace/7/99/a.md", 7, 99) is True
    assert pointer_is_workspace("workspace/8/99/a.md", 7, 99) is False


def test_report_and_bid_draft_naming_and_latest_selection():
    """CC20：报告/投标草稿命名可复现；审定保存按前缀取最新一版。"""
    assert report_draft_name(12, 3) == "report-12-rev3.md"
    assert bid_draft_name(7, 2) == "bid-7-section2.md"
    assert bid_draft_prefix(7, 2) == "bid-7-section2"
    drafts = [
        {"name": "bid-7-section2.md", "created_at": "2026-12-01T00:00:00Z"},
        {"name": "bid-7-section2.md", "created_at": "2026-12-02T00:00:00Z"},
        {"name": "bid-7-section3.md", "created_at": "2026-12-03T00:00:00Z"},
    ]
    latest = latest_draft(drafts, prefix=bid_draft_prefix(7, 2))
    assert latest is not None and latest["created_at"] == "2026-12-02T00:00:00Z"
    assert latest_draft(drafts, prefix="bid-9-section1") is None


def test_store_artifact_workspace_prefix_and_version_chain():
    class _Ev:
        def __init__(self, kind: str, payload: dict) -> None:
            self.kind, self.payload = kind, payload

    class _Rec:
        backend = "on"
        tenant_id = 7
        run_id = 99
        _session = None

        def __init__(self) -> None:
            self.events: list[_Ev] = []
            self._sink = self

        async def append(self, kind: str, payload: dict) -> None:
            self.events.append(_Ev(kind, payload))

    async def store(name: str, content: bytes, mime: str) -> str:
        return f"local:{name}"

    rec = _Rec()
    p1 = asyncio.run(store_artifact(rec, name="a.md", content=b"v1", mime="text/markdown",
                                    store=store, workspace=True))
    p2 = asyncio.run(store_artifact(rec, name="a.md", content=b"v2", mime="text/markdown",
                                    store=store, workspace=True))
    assert p1["name"] == "workspace/7/99/a.md" and p1["workspace"] is True
    assert p1["uri"] == "local:workspace/7/99/a.md"
    assert p1["version"] == 1 and p2["version"] == 2
    assert [e.kind for e in rec.events] == ["ARTIFACT_WRITTEN", "ARTIFACT_WRITTEN"]


def test_promote_copies_into_published_namespace(monkeypatch):
    monkeypatch.setattr(workspace, "get_object_raw", lambda key: b"draft-body")
    captured = {}

    def fake_put(tenant_id, object_id, raw, purpose, original_name):
        captured.update({"tenant": tenant_id, "raw": raw, "purpose": purpose,
                         "name": original_name})
        return f"{purpose}/{tenant_id}/{object_id}", "sha-1"

    monkeypatch.setattr(workspace, "put_object", fake_put)
    out = asyncio.run(workspace.promote(tenant_id=7, run_id=99,
                                        storage_key="workspace/7/99/a.md", name="a.md",
                                        approver="alice"))
    assert out["workspace"] is False and out["promoted_from"] == "workspace/7/99/a.md"
    assert out["approved_by"] == "alice"
    assert captured["purpose"] == "artifacts" and captured["raw"] == b"draft-body"


class _FakeValkey:
    def __init__(self) -> None:
        self.store: dict[str, list[str]] = {}

    async def delete(self, key: str) -> int:
        self.store.pop(key, None)
        return 1

    async def rpush(self, key: str, *vals: str) -> int:
        self.store.setdefault(key, []).extend(vals)
        return len(self.store[key])

    async def expire(self, key: str, ttl: int) -> bool:
        return True


def test_cleanup_run_deletes_only_expired_drafts(monkeypatch):
    old_ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 20 * 86400))
    new_ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    async def fake_list(_tenant_id: int, _run_id: int) -> list[dict]:
        return [
            {"name": "old.md", "storage_key": "workspace/7/99/old.md",
             "workspace": True, "created_at": old_ts},
            {"name": "new.md", "storage_key": "workspace/7/99/new.md",
             "workspace": True, "created_at": new_ts},
        ]

    deleted: list[str] = []
    from infra import storage

    monkeypatch.setattr(workspace, "list_drafts", fake_list)
    monkeypatch.setattr(storage, "delete_object", lambda key: deleted.append(key) or True)
    fake = _FakeValkey()
    monkeypatch.setattr(workspace, "get_valkey", lambda: fake)
    n = asyncio.run(workspace.cleanup_run(7, 99))
    assert n == 1 and deleted == ["workspace/7/99/old.md"]
    kept = fake.store.get("workspace:index:7:99") or []
    assert any("new.md" in row for row in kept) and not any("old.md" in row for row in kept)
