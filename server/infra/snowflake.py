"""雪花 ID 生成器（TECH §11-3 定案：全部表 bigint 雪花，多写与分库预留）。

结构：1 符号位 | 41 毫秒时间戳 | 10 机器位 | 12 序列位。
worker 节点用环境变量区分 machine_id。
"""

import os
import threading
import time

_EPOCH_MS = 1700000000000  # 自定义纪元（2023-11-14）
_MACHINE_BITS = 10
_SEQUENCE_BITS = 12
_MACHINE_MAX = (1 << _MACHINE_BITS) - 1
_SEQUENCE_MAX = (1 << _SEQUENCE_BITS) - 1
_MACHINE_SHIFT = _SEQUENCE_BITS
_TS_SHIFT = _MACHINE_BITS + _SEQUENCE_BITS


class Snowflake:
    def __init__(self, machine_id: int | None = None) -> None:
        if machine_id is None:
            machine_id = int(os.environ.get("NOVA_MACHINE_ID", "1"))
        if not 0 <= machine_id <= _MACHINE_MAX:
            raise ValueError(f"machine_id out of range [0,{_MACHINE_MAX}]")
        # 机器位混入 PID 散列（2026-11-22 修复）：taskiq fork 的子进程/同机多容器若共用同一
        # machine_id，同毫秒同序列会生成重复 ID（rule_job_log 主键冲突实证）。
        # env 基数 ×32 + pid%32：compose 各服务设不同 NOVA_MACHINE_ID（api=1/worker=2/scheduler=3），
        # 同容器内 fork 子进程按 PID 散开；跨进程同模冲突概率 ≈ pid 差为 32 的倍数，可忽略。
        pid_offset = os.getpid() % 32
        self._machine = min(_MACHINE_MAX, machine_id * 32 + pid_offset)
        self._lock = threading.Lock()
        self._last_ts = 0
        self._seq = 0

    def next_id(self) -> int:
        with self._lock:
            ts = int(time.time() * 1000)
            if ts == self._last_ts:
                self._seq = (self._seq + 1) & _SEQUENCE_MAX
                if self._seq == 0:  # 当前毫秒序列耗尽，自旋到下一毫秒
                    while ts <= self._last_ts:
                        ts = int(time.time() * 1000)
            else:
                self._seq = 0
            self._last_ts = ts
            return ((ts - _EPOCH_MS) << _TS_SHIFT) | (self._machine << _MACHINE_SHIFT) | self._seq


_gen = Snowflake()


def new_id() -> int:
    return _gen.next_id()
