"""EV2 Skill 正文哈希治理（从 skill_registry.py 拆出，W3.4 棘轮口径）。

问题：`ai_skill.body_hash` 已落库但发布与装配均不消费它——审计链记录「批准了什么」、
Git 记录「仓库里是什么」、运行时装配的是 loader 读到的正文，三者之间没有机器强制一致性。
G1–G4 全部门禁的效力以「评测对象 = 运行对象」为前提。对标 harness 用 sha256 寻址贯穿
全链（快照/归档回执/评测/发布/采用逐字节核对，`skillclaw_evolve.py:280-309`）回答同一问题：
**批准的即所发布的，所发布的即所运行的**。
"""
from __future__ import annotations

import hashlib

from .skill_loader import SkillSpec


def body_digest(body: str) -> str:
    """正文 sha256（与 sync_registry 写入口径同源；EV2 发布/装配哈希强校验的基准）。"""
    return hashlib.sha256(str(body).strip().encode()).hexdigest()


def assert_body_consistent(row, spec: SkillSpec) -> None:
    """EV2 哈希强校验（fail-closed）：DB 行登记的 body_hash 必须与镜像正文一致。

    - 不一致 → SKILL.BODY_DRIFT：镜像与 Git/DB 漂移（发布窗口错版本、热修未入库、行被改），
      宁可停该 Skill 也不运行未批准正文；
    - row.body_hash 为空 → SKILL.BODY_HASH_MISSING：该行未经 `sync_registry` 正常登记，
      无法证明「批准的即所运行的」，同样拒绝（legacy/unsynced 回退路径不经过本函数）。

    异常类型运行期从 skill_registry 取（避免顶层循环导入）。
    """
    from .skill_registry import SkillNotAvailable

    if not row.body_hash:
        raise SkillNotAvailable(
            "SKILL.BODY_HASH_MISSING",
            f"{row.skill_id}@{row.version} 未登记正文哈希（请执行 sync_registry）",
        )
    digest = body_digest(spec.body)
    if row.body_hash != digest:
        raise SkillNotAvailable(
            "SKILL.BODY_DRIFT",
            f"{row.skill_id}@{row.version} 正文哈希漂移：DB={row.body_hash[:12]}… 镜像={digest[:12]}…",
        )


def assert_publishable(row, spec: SkillSpec) -> str:
    """EV2 发布校验：gray/active 状态迁移前必须证明「批准的 = 镜像里的」，返回 body_hash 供审计留痕。"""
    assert_body_consistent(row, spec)
    return row.body_hash


__all__ = ["assert_body_consistent", "assert_publishable", "body_digest"]
