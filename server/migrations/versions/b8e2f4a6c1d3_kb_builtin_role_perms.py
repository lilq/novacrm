"""内置角色补 KB 权限（知识库检索/建档/审核）

背景：kb.search 工具的 required_permission=kb.read，而内置角色 permissions 里从未登记 kb 域——
除 tenant_admin（*:*）外，所有角色的 AI 知识检索都会被 RBAC 判为 PERM_DENIED；
知识库 REST 页面却不受该权限约束，形成「页面能看、AI 不能用」的假象。

- 经理 / 投标负责人：read + write + review（可建档、可审待审区）
- 代表 / 投标人员：read（AI 检索与问答可用）
- tenant_admin 已是 *:*，不改；自定义角色（builtin=0）不动。

Revision ID: b8e2f4a6c1d3
Revises: e3b7c1a9d5f2
Create Date: 2026-12-05
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b8e2f4a6c1d3"
down_revision = "e3b7c1a9d5f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # permissions 列是 json（不是 jsonb）：先转 jsonb 做键合并，再转回 json。
    op.execute(sa.text(
        "UPDATE sys_role SET permissions = (jsonb_set("
        "COALESCE(permissions::jsonb, '{}'::jsonb), '{kb}', '[\"read\",\"write\",\"review\"]'::jsonb, true))::json "
        "WHERE builtin = 1 AND code IN ('sales_manager','bid_head')"))
    op.execute(sa.text(
        "UPDATE sys_role SET permissions = (jsonb_set("
        "COALESCE(permissions::jsonb, '{}'::jsonb), '{kb}', '[\"read\"]'::jsonb, true))::json "
        "WHERE builtin = 1 AND code IN ('sales_rep','bid_staff')"))


def downgrade() -> None:
    op.execute(sa.text(
        "UPDATE sys_role SET permissions = (permissions::jsonb - 'kb')::json "
        "WHERE builtin = 1 AND code IN ('sales_manager','bid_head','sales_rep','bid_staff')"))
