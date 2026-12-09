"""W3.1 雪花 ID 并发正确性：多副本/多线程 1 万次无重复。"""
from __future__ import annotations

import threading

import pytest

from infra.snowflake import Snowflake


def test_snowflake_10k_unique_multithread() -> None:
    """同一生成器被 10 线程并发取 1 万次，ID 必须全局唯一（验收：并发建单 1 万无重复）。"""
    gen = Snowflake(machine_id=0, hostname="api-1")
    ids: list[int] = []
    lock = threading.Lock()

    def worker() -> None:
        local = [gen.next_id() for _ in range(1000)]
        with lock:
            ids.extend(local)

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(ids) == 10_000
    assert len(set(ids)) == 10_000  # 无重复


def test_snowflake_distinct_machines_no_collision() -> None:
    """不同 machine_id 的副本即使同毫秒同序列也不撞号（机器位隔离）。"""
    a = Snowflake(machine_id=1, hostname="api-1")
    b = Snowflake(machine_id=2, hostname="api-2")
    ids = {a.next_id() for _ in range(500)} | {b.next_id() for _ in range(500)}
    assert len(ids) == 1000


def test_snowflake_out_of_range_raises() -> None:
    """machine_id 越界必须报错（不得 min() 饱和静默误导）。"""
    with pytest.raises(ValueError):
        Snowflake(machine_id=2000)
