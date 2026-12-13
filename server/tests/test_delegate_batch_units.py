"""HM2 并行委派单测：并发闸/取消标记/fanout 并行度——Valkey 用内存 stub，DB 会话用假体。"""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager

import pytest

import ai.delegation as dlg
import infra.db as infra_db
import infra.ratelimit as rl
from ai.delegation import DelegateCard, DELEGATE_BATCH_MAX, delegate, delegate_batch

pytestmark = [pytest.mark.asyncio]


class _StubValkey:
    """最小异步 Valkey 替身：incr/decr/expire/get/set（单测够用）。"""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def incr(self, key: str) -> int:
        self.store[key] = str(int(self.store.get(key, "0")) + 1)
        return int(self.store[key])

    async def decr(self, key: str) -> int:
        self.store[key] = str(int(self.store.get(key, "0")) - 1)
        return int(self.store[key])

    async def expire(self, key: str, ttl: int) -> None:
        self.store[f"{key}:ttl"] = str(ttl)

    async def get(self, key: str):
        return self.store.get(key)

    async def set(self, key: str, value: str, ex: int | None = None):
        self.store[key] = value
        if ex:
            self.store[f"{key}:ttl"] = str(ex)


@pytest.fixture()
def stub_valkey(monkeypatch):
    stub = _StubValkey()
    monkeypatch.setattr(rl, "get_valkey", lambda: stub)
    return stub


@pytest.fixture()
def fake_session(monkeypatch):
    class _FakeSession:
        async def commit(self):
            return None

    @asynccontextmanager
    async def _fake_tenant_session(tenant_id):
        yield _FakeSession()

    monkeypatch.setattr(infra_db, "tenant_session", _fake_tenant_session)
    return None


def _specs(n: int) -> list[dict]:
    return [{"target_agent": "a4_intel", "skill_id": "intel.scan",
             "task_text": f"调研竞对 {i}"} for i in range(n)]


async def test_delegate_cancel_precheck_short_circuits(stub_valkey):
    """取消标记 → delegate 在任何 DB/LLM 开销之前返回 interrupted（启动前拦截语义）。"""
    child_run_id = 987654321
    await rl.mark_delegate_cancel(child_run_id)
    card = DelegateCard(parent_run_id=1, depth=1, target_agent="a4_intel",
                        skill_id="intel.scan", task_text="x" * 10)
    out = await delegate(None, tenant_id=1, user_id=1, realname="tester", card=card,
                         child_run_id=child_run_id)
    assert out["ok"] is False and out.get("interrupted") is True
    assert out["reason"] == "DELEGATE.INTERRUPTED"


async def test_delegate_batch_rejects_bad_specs(stub_valkey, fake_session):
    with pytest.raises(ValueError, match="为空"):
        await delegate_batch(tenant_id=1, user_id=1, realname="t", parent_run_id=1, specs=[])
    with pytest.raises(ValueError, match="上限"):
        await delegate_batch(tenant_id=1, user_id=1, realname="t", parent_run_id=1,
                             specs=_specs(DELEGATE_BATCH_MAX + 1))


async def test_delegate_batch_slot_busy_returns_busy(stub_valkey, fake_session):
    """租户并发槽已满 → 不执行任何卡，返回 SLOTS_BUSY（Valkey 计数不被破坏）。"""
    stub_valkey.store["deleg:slots:1"] = "1"  # limit=1 已占满
    out = await delegate_batch(tenant_id=1, user_id=1, realname="t", parent_run_id=1,
                               specs=_specs(2), concurrency=1)
    assert out["ok"] is False and out["reason"] == "DELEGATE.SLOTS_BUSY"
    assert stub_valkey.store["deleg:slots:1"] == "1"  # DECR 回补，无脏计数


async def test_delegate_batch_runs_parallel_and_settles(stub_valkey, fake_session, monkeypatch):
    """4 卡并发（concurrency=4）：启动时间重叠（并行生效）；结算计数正确。"""
    started: list[float] = []

    async def fake_delegate(session, *, tenant_id, user_id, realname, card,
                            child_run_id=None, fanout_id=None, fanout_index=None):
        started.append(time.monotonic())
        await asyncio.sleep(0.15)
        assert fanout_id is not None and fanout_index is not None
        return {"ok": True, "child_run_id": str(child_run_id), "fanout_index": fanout_index}

    monkeypatch.setattr(dlg, "delegate", fake_delegate)

    async def _backend_off(self, tenant_id, flag_reader=None):
        return "off"

    from ai.runlog.recorder import RunRecorder

    monkeypatch.setattr(RunRecorder, "resolve_backend_for", _backend_off)

    out = await delegate_batch(tenant_id=1, user_id=1, realname="t", parent_run_id=42,
                               specs=_specs(4), concurrency=4)
    assert out["ok"] is True and out["total"] == 4
    assert out["succeeded"] == 4 and out["failed"] == 0 and out["interrupted"] == 0
    assert len(started) == 4
    assert max(started) - min(started) < 0.1  # 4 卡几乎同时启动（并行生效；串行会相隔 ≥0.15s）
    assert out["results"][0]["fanout_index"] == 0
    assert out["fanout_id"].isdigit()


async def test_delegate_batch_partial_settlement_on_child_failure(stub_valkey, fake_session,
                                                                  monkeypatch):
    """子任务失败不整批回滚（部分结算语义）：失败计数入结算，成功卡正常返回。"""

    async def fake_delegate(session, *, tenant_id, user_id, realname, card,
                            child_run_id=None, fanout_id=None, fanout_index=None):
        if fanout_index == 1:
            raise RuntimeError("llm down")
        return {"ok": True, "child_run_id": str(child_run_id), "fanout_index": fanout_index}

    monkeypatch.setattr(dlg, "delegate", fake_delegate)
    out = await delegate_batch(tenant_id=1, user_id=1, realname="t", parent_run_id=42,
                               specs=_specs(3), concurrency=2)
    assert out["succeeded"] == 2 and out["failed"] == 1 and out["interrupted"] == 0
    assert out["results"][1]["ok"] is False and "llm down" in out["results"][1]["error"]


async def test_cancel_marker_roundtrip(stub_valkey):
    cid = 12345
    assert await rl.is_delegate_cancelled(cid) is False
    assert await rl.mark_delegate_cancel(cid) is True
    assert await rl.is_delegate_cancelled(cid) is True
