"""雪花 ID 生成器（TECH §11-3 定案：全部表 bigint 雪花，多写与分库预留）。

结构：1 符号位 | 41 毫秒时间戳 | 10 机器位 | 12 序列位。
worker 节点用环境变量区分 machine_id。
"""

import os
import re
import socket
import threading
import time

_EPOCH_MS = 1700000000000  # 自定义纪元（2023-11-14）
_MACHINE_BITS = 10
_SEQUENCE_BITS = 12
_MACHINE_MAX = (1 << _MACHINE_BITS) - 1
_SEQUENCE_MAX = (1 << _SEQUENCE_BITS) - 1
_MACHINE_SHIFT = _SEQUENCE_BITS
_TS_SHIFT = _MACHINE_BITS + _SEQUENCE_BITS


def _host_ordinal(hostname: str | None) -> int | None:
    """从容器主机名末尾的 `-<数字>` 推导副本序号（Docker Compose scale：`<proj>-api-1/2`）。

    `--scale api=2` 时两副本共用同一 NOVA_MACHINE_ID，且 entrypoint `exec` 后主进程恒为 PID 1，
    `pid%32` 跨容器恒为 1，无法区分 → 同毫秒同序列会生成重复 bigint。用主机名尾号把副本散到
    同一 machine_id 块（32 槽）内的不同偏移，使多副本默认安全。
    仅匹配 `-<数字>` 后缀（不含固定名如 `novacrm-api`），避免误伤普通主机名。无尾号返回 None。
    """
    if not hostname:
        return None
    m = re.search(r"-(\d+)$", hostname)
    return int(m.group(1)) if m else None


class Snowflake:
    def __init__(self, machine_id: int | None = None, hostname: str | None = None) -> None:
        if machine_id is None:
            machine_id = int(os.environ.get("NOVA_MACHINE_ID", "1"))
        if not 0 <= machine_id <= _MACHINE_MAX:
            raise ValueError(f"machine_id out of range [0,{_MACHINE_MAX}]")
        # 机器位 = machine_id 块（×32）+ 块内偏移。偏移优先取主机名尾号（多副本区分），
        # 否则回退 PID%32（同容器 fork 子进程区分）。各服务仍须配不同 NOVA_MACHINE_ID
        # （api=1 / worker=2/4/5 / file-worker=3 / scheduler=6），否则跨服务仍可能同号。
        host = _host_ordinal(hostname if hostname is not None else socket.gethostname())
        local = (host if host is not None else os.getpid()) % 32
        self._machine = min(_MACHINE_MAX, machine_id * 32 + local)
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
