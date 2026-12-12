"""事件级裁决门（M7）：写入前 checker 链，任一抛 `EventRejected` = 否决该事件。

对齐 prodagent `bus.py:131-141` 语义：checker 抛错 = 否决（fail-closed，外部可拦但不改写）。
首批内置 checker：止血（kill switch 开启后拒绝提案/工具类事件——止血语义从「AI 不再执行」
延伸到「AI 不再产生新提案事实」）与密级（payload 不得携带超出密级上限的明文段）。

checker 是**同步纯函数**（签名 `(recorder, kind, payload) -> None`，抛 EventRejected 即否决）；
不查库不触网——需要运行时状态的（止血开关、密级上限）由 RunRecorder 构造时快照注入。
"""
from __future__ import annotations

from collections.abc import Callable

from ai.runlog.events import (
    KIND_PROPOSAL_CREATED, KIND_TOOL_CALLED, KIND_TOOL_RESULT,
)

Checker = Callable[["object", str, dict], None]


class EventRejected(Exception):
    """裁决门否决：该事件不落库。on 态下冒泡阻断动作提交，shadow 态只告警留痕。"""


# 密级载体：payload 中允许出现的明文段键（其余 *_plain 类键一律视为越界携带）
_PLAIN_KEY_SUFFIX = "_plain"


def _check_kill_switch(recorder, kind: str, payload: dict) -> None:
    """止血 checker：kill switch 开启后，提案/工具事件不再产生新事实。"""
    if recorder.kill_switch_on and kind in (KIND_PROPOSAL_CREATED, KIND_TOOL_CALLED, KIND_TOOL_RESULT):
        raise EventRejected("KILL.RUNNING：止血开启，拒绝产生新提案/工具事实")


def _check_data_class(recorder, kind: str, payload: dict) -> None:
    """密级 checker：payload 不得携带 `*_plain` 明文段（正文一律 digest 化，M3 约定）。"""
    leaked = [k for k in payload if str(k).endswith(_PLAIN_KEY_SUFFIX)]
    if leaked:
        raise EventRejected(f"payload 明文段越界携带: {leaked}（大产物走 ARTIFACT_WRITTEN 指针）")


_CHECKERS: list[Checker] = [_check_kill_switch, _check_data_class]


def register_event_checker(fn: Checker) -> None:
    """注册追加式 checker（集团级治理等扩展点；不改核心代码）。"""
    _CHECKERS.append(fn)


def list_checkers() -> list[Checker]:
    return list(_CHECKERS)


def run_checkers(recorder, kind: str, payload: dict) -> None:
    """顺序执行 checker 链；任一否决即挡（先到先挡，不聚合——与 fail-closed 门语义一致）。"""
    for checker in _CHECKERS:
        checker(recorder, kind, payload)


__all__ = ["EventRejected", "Checker", "register_event_checker", "list_checkers", "run_checkers"]
