"""租户 Agent 入职文档服务（AI_INSIGHT_GOVERNANCE_DESIGN §4.11）。

口径：业务词典/字段语义/禁区/样例任务显式化；版本化 + 审批后进入上下文装配 Z0/Z1，
不进入 Z5 数据区，不替代权限判定。
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.audit_chain import audit_write
from infra.snowflake import new_id
from modules.agent_manifest.models import TenantAgentManifest

DEFAULT_MANIFEST = {
    "business_glossary": {
        "lead": "线索：尚未立项的潜在项目",
        "opportunity": "商机/项目：已立项并进入销售阶段",
        "customer": "客户：合同主体/业主",
        "receivable": "回款：审批通过的实际到账记录",
    },
    "field_semantics": {
        "crm_opportunity.stage_code": "阶段编码；won/lost/closed 为终态",
        "crm_opportunity.win_rate": "赢率 0-100，由阶段模板或人工维护",
        "crm_lead.status": "0待处理/1跟进中/2培育中/3已立项/4无效",
    },
    "forbidden_actions": [
        "不得删除业务数据（逻辑删也需人工确认）",
        "不得审批自己的单据",
        "不得把 L3/L4 内容写入外发报告或提示词",
        "不得绕过 Tool Gateway 直接写业务表",
    ],
    "sample_tasks": [
        "根据本周新增线索生成跟进建议，但不得自动改负责人",
        "对逾期商机输出风险提示，引用事实包字段",
    ],
}


def _sha(content: dict) -> str:
    blob = json.dumps(content, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


async def get_active(session: AsyncSession, tenant_id: int) -> TenantAgentManifest | None:
    return (await session.execute(select(TenantAgentManifest).where(
        TenantAgentManifest.tenant_id == tenant_id,
        TenantAgentManifest.status == "approved",
        TenantAgentManifest.deleted_at.is_(None)).order_by(
        TenantAgentManifest.manifest_version.desc()).limit(1))).scalars().first()


async def create_version(session: AsyncSession, tenant_id: int, content: dict | None,
                         actor: tuple[int, str]) -> TenantAgentManifest:
    uid, uname = actor
    payload = content or DEFAULT_MANIFEST
    max_v = (await session.execute(select(func.max(TenantAgentManifest.manifest_version)).where(
        TenantAgentManifest.tenant_id == tenant_id,
        TenantAgentManifest.deleted_at.is_(None)))).scalar() or 0
    row = TenantAgentManifest(
        id=new_id(), tenant_id=tenant_id, manifest_version=int(max_v) + 1,
        content=payload, content_sha=_sha(payload), status="draft",
        creator_id=uid, creator_name=uname,
    )
    session.add(row)
    await session.flush()
    return row


async def approve(session: AsyncSession, tenant_id: int, manifest_id: int,
                  actor: tuple[int, str]) -> TenantAgentManifest | None:
    uid, uname = actor
    row = (await session.execute(select(TenantAgentManifest).where(
        TenantAgentManifest.id == manifest_id, TenantAgentManifest.tenant_id == tenant_id,
        TenantAgentManifest.deleted_at.is_(None)))).scalars().first()
    if row is None:
        return None
    row.status = "approved"
    row.approved_by = uid
    row.approved_at = datetime.now(UTC)
    row.modifier_id, row.modifier_name = uid, uname
    await audit_write(session, tenant_id, category="AGENT", action="manifest.approve",
                      actor_id=uid, actor_name=uname, target_type="tenant_agent_manifest",
                      target_id=str(row.id),
                      after={"manifest_version": row.manifest_version, "sha": row.content_sha})
    await session.flush()
    return row


def context_text(manifest: TenantAgentManifest | None) -> str:
    if manifest is None:
        return ""
    content = manifest.content or {}
    parts = [f"租户 Agent 入职文档 v{manifest.manifest_version}（sha={manifest.content_sha[:12]}）"]
    for key in ("business_glossary", "field_semantics", "forbidden_actions", "sample_tasks"):
        value = content.get(key)
        if value:
            parts.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    return "\n".join(parts)


__all__ = ["DEFAULT_MANIFEST", "approve", "context_text", "create_version", "get_active"]
