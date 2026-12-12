"""EV9 租约 + fencing token 单测（抢占互斥 / 单调 fence / 持有者校验 / fence 丢失自杀语义）。

用 fakeredis 模拟 Valkey（无网络依赖；未安装则跳过 DB 语义用例，纯逻辑用例保留）。
"""
import asyncio

from infra.lease import FENCE_PREFIX, LEASE_PREFIX, Lease, acquire_lease


class _FakeValkey:
    """最小 Valkey 语义桩：SET NX EX / GET / DEL / INCR / eval(lua 不支持 → 桩内实现)。"""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttl: dict[str, int] = {}
        self.counters: dict[str, int] = {}

    async def set(self, key: str, value: str, *, nx: bool = False, ex: int | None = None):
        if nx and key in self.store:
            return False
        self.store[key] = value
        if ex:
            self.ttl[key] = ex
        return True

    async def get(self, key: str):
        return self.store.get(key)

    async def delete(self, key: str):
        return 1 if self.store.pop(key, None) is not None else 0

    async def incr(self, key: str):
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]

    async def eval(self, script: str, numkeys: int, *args):
        # 只支持 acquire_lease 用到的两种模式（GET+EXPIRE 校验 token / GET+DEL 校验 token）
        if "EXPIRE" in script:
            token, ttl = args[1], int(args[2])
            if self.store.get(args[0]) == token:
                self.ttl[args[0]] = ttl
                return 1
            return 0
        if "DEL" in script:
            if self.store.get(args[0]) == args[1]:
                self.store.pop(args[0])
                return 1
            return 0
        raise AssertionError("未支持的 eval 调用")


def _install(monkeypatch) -> _FakeValkey:
    v = _FakeValkey()
    monkeypatch.setattr("infra.lease.get_valkey", lambda: v)
    return v


def test_lease_module_constants():
    assert LEASE_PREFIX and FENCE_PREFIX and LEASE_PREFIX != FENCE_PREFIX


def test_lease_dataclass_semantics():
    lease = Lease("k", "tok", 7, 900)
    assert lease.fence == 7 and lease.key == "k"


def test_acquire_mutual_exclusion():
    """互斥：第一个实例持有租约期间，第二个实例 acquire 失败（不重发）。"""
    from unittest.mock import patch

    v = _FakeValkey()
    async def run():
        with patch("infra.lease.get_valkey", lambda: v):
            async with acquire_lease("job:x", ttl_s=60) as lease1:
                assert lease1 is not None
                async with acquire_lease("job:x", ttl_s=60) as lease2:
                    assert lease2 is None  # 持有中：他人抢占失败
                # 释放后可再次抢占
            async with acquire_lease("job:x", ttl_s=60) as lease3:
                assert lease3 is not None
    asyncio.run(run())


def test_fence_monotonic():
    """fence 单调递增：后抢到的实例 fence 更大（迟到写入可被拒绝）。"""
    from unittest.mock import patch

    v = _FakeValkey()
    fences = []
    async def run():
        with patch("infra.lease.get_valkey", lambda: v):
            for _ in range(3):
                async with acquire_lease("job:y", ttl_s=60) as lease:
                    fences.append(lease.fence)
    asyncio.run(run())
    assert fences == sorted(fences) and len(set(fences)) == 3


def test_lease_renew_requires_same_owner():
    """续约只允许持有者本人：token 不匹配 → 续约失败（fence 丢失 → 调用方自杀）。"""
    from unittest.mock import patch

    v = _FakeValkey()
    async def run():
        with patch("infra.lease.get_valkey", lambda: v):
            async with acquire_lease("job:z", ttl_s=60) as lease:
                assert lease is not None
                assert await lease.check() is True          # 本人续约成功
                v.store[LEASE_PREFIX + "job:z"] = "attacker-token"  # 被他人接管（模拟过期抢占）
                assert await lease.check() is False          # fence 丢失 → 自杀信号
    asyncio.run(run())
