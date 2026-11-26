"""rbac 最小判定（I4；TOOLS §4 判定链步骤 2 的「功能权限」源）。

required_permission 词表与内置角色 permissions JSON 对齐（modules/identity BUILTIN_ROLES）：
  domain = 工具 ID 首段（crm/kb/report/config…），action ∈ {read, write, manage, *}。
判定：perms['*'] 含 '*'（租户管理员）放行；否则需 domain 命中且 action 精确/通配匹配。
本模块只承担四源中的「执行人权限」一源（B-W01 已收口）：Agent 能力（agents.yaml）/Skill 白名单
（skill_loader max_effect）/全局禁列（kernel）与 admission 渠道强度（contracts.resolve_strength）
各自在 declare_effect / 入口判定里生效——本文件不再承担其余源的占位声明。
"""

from __future__ import annotations


def has(permissions: dict[str, list[str]], required_permission: str) -> bool:
    if not required_permission:
        return True  # 无权限要求的工具（纯内部）
    star = permissions.get("*", [])
    if "*" in star:
        return True
    domain, _, action = required_permission.partition(".")
    acts = permissions.get(domain, [])
    if "*" in acts:
        return True
    # 精确匹配（B-W01 修正：原 action.startswith(a) 允许 acts=['wri'] 通过 required='crm.write'
    # 的检查——前缀放宽属权限升级缺陷；词表语义 = 精确 action 名或 '*' 通配）
    return any(a == "*" or action == a for a in acts)
