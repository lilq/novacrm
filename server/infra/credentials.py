"""凭证引用模式（HM8，AI_HARNESS_MIGRATION_DESIGN §2.6）。

不变量（TECH §1 依赖零新增；12-Factor 配置/凭证分离）：
- 配置面只存**引用**：`$ENV:VAR_NAME`（进程环境变量）或 `$REF:cred_name`（sys_credential 表）；
  旧形态「裸大写环境变量名」继续兼容（= `$ENV:` 语义）。
- **每次操作 resolve 一次、绝不跨操作缓存**——不缓存本身就是热更新机制：轮换凭证下一个
  请求即生效（dsh credentials 同款设计）。禁止调用方把返回值存入模块级状态。
- 失败语义 fail-closed：解析不到返回 None，调用方按无凭证处理（不得回退默认密钥）。
- 平台级凭证行 `tenant_id IS NULL`；租户凭证行绑定租户——RLS 策略「平台 ∪ 本租户」，
  与 SysFeatureFlag 同款读取模式（bind_tenant + or_ 条件）。
"""
from __future__ import annotations

import os

from sqlalchemy import BigInteger, String, Text, select, or_
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import AuditMixin, Base, TenantMixin
from infra.log import get_logger

log = get_logger("credentials")

ENV_PREFIX = "$ENV:"
REF_PREFIX = "$REF:"


class SysCredential(Base, TenantMixin, AuditMixin):
    """凭证存表（HM8）：配置/日志/导出面永不出现明文；DB 内 value_secret 由 RLS + 台账保护。

    静态加密升级路径：列名保留 value_secret——接入 KMS 信封加密时仅改写入/读取两端，
    消费方语义（resolve 一次不缓存）不变。
    """

    __tablename__ = "sys_credential"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)  # 凭证名（$REF: 引用键）
    value_secret: Mapped[str] = mapped_column(Text, nullable=False)  # 凭证值（升级 KMS 时置换存储格式）
    description: Mapped[str | None] = mapped_column(String(256), nullable=True)

    __table_args__ = (
        # 同名凭证租户内唯一；平台级（NULL）与租户级并存（租户行覆盖平台行）
        # （唯一索引写成 COALESCE 表达式由迁移层落；ORM 侧仅声明索引名）
    )


def is_credential_reference(value: object) -> bool:
    """配置值是否为合法凭证引用形态（check_contracts 同口径）。"""
    if not isinstance(value, str):
        return False
    return value.startswith(ENV_PREFIX) or value.startswith(REF_PREFIX)


def resolve_env_ref(ref: str) -> str | None:
    """同步解析：仅支持 $ENV:（进程环境）；$REF: 需 DB，走 async 版本。"""
    if ref.startswith(ENV_PREFIX):
        return os.environ.get(ref[len(ENV_PREFIX):]) or None
    return None


async def resolve_credential(reference: str, tenant_id: int | None = None) -> str | None:
    """解析凭证引用（每次调用实时解析，不缓存）。

    - `$ENV:VAR` → 进程环境变量；
    - `$REF:name` → sys_credential（租户行优先，平台行 NULL 兜底）；
    - 裸大写名（旧形态兼容）→ 视为环境变量名；
    - 其余字面量 → 原样返回（非凭证字段可透传）。
    解析不到返回 None（fail-closed：调用方不得伪造默认值）。
    """
    if not isinstance(reference, str) or not reference:
        return None
    if reference.startswith(ENV_PREFIX):
        return os.environ.get(reference[len(ENV_PREFIX):]) or None
    if reference.startswith(REF_PREFIX):
        name = reference[len(REF_PREFIX):]
        return await _lookup_db_credential(name, tenant_id)
    if reference.isupper() and reference.replace("_", "").isalnum():
        return os.environ.get(reference) or None  # 旧形态：裸环境变量名
    return reference  # 非引用形态（字面量）透传——本函数只对凭证字段调用


async def _lookup_db_credential(name: str, tenant_id: int | None) -> str | None:
    """sys_credential 查找：租户行 > 平台行；RLS 显式绑定（与 is_flag_value 同模式）。"""
    from infra.db import bind_tenant, provide_session

    session_gen = provide_session()
    session = await session_gen.__anext__()
    try:
        await bind_tenant(session, tenant_id)
        conds = [SysCredential.name == name,
                 or_(SysCredential.tenant_id.is_(None),
                     (SysCredential.tenant_id == tenant_id) if tenant_id is not None
                     else SysCredential.tenant_id.is_(None))]
        rows = (await session.execute(select(SysCredential).where(*conds))).scalars().all()
    finally:
        await session_gen.aclose()
    tenant_row = next((r for r in rows if tenant_id is not None and r.tenant_id == tenant_id), None)
    platform_row = next((r for r in rows if r.tenant_id is None), None)
    row = tenant_row or platform_row
    if row is None:
        await log.awarning("credential not found (fail-closed)", name=name)
        return None
    return row.value_secret or None


__all__ = ["SysCredential", "is_credential_reference", "resolve_credential", "resolve_env_ref"]
