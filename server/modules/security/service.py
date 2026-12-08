"""安全基线服务（AI_SECURITY §3.1/§5.3/§5.4/§7.1/§8.2）。

职责：
- 安全事件台账（SEC-P0/P1/P2）与数据出域台账的写入/查询/阈值判定
- 标识豁免双人登记与生效判定
- 密码重置一次性令牌、MFA 恢复码
- 密钥登记（ensure_default_keys 让「无 owner 的 key」在元数据层不可能出现）
"""
from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from infra.metrics import SECURITY_EVENTS
from infra.security import blind_index, hash_password
from infra.snowflake import new_id

from .models import (
    DataEgressEvent,
    KeyRegistry,
    LabelingWaiver,
    SecurityEvent,
    SysMfaRecoveryCode,
    SysPasswordReset,
)

SEVERITIES = ("SEC-P0", "SEC-P1", "SEC-P2")
SEC_EVENT_STATUS = ("open", "investigating", "contained", "closed")

# 出域批量阈值（§5.3：单会话 >50 对象或累计 >5000 行 → 第二人确认）
EGRESS_OBJECT_THRESHOLD = 50
EGRESS_ROW_THRESHOLD = 5000

PASSWORD_RESET_TTL_MIN = 30
MFA_RECOVERY_CODE_COUNT = 10


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime | None) -> datetime | None:
    """外部传入的 datetime 统一为 UTC-aware（pydantic 可能给 naive，直接比较会 TypeError）。"""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


# ── 权限纪元（下载 ticket 随动，§5.2）──────────────────────────────────────

async def tenant_acl_epoch(session: AsyncSession, tenant_id: int) -> int:
    """读取租户当前权限纪元（sys_tenant 无 RLS；成员/角色变更触发器 +1）。"""
    from sqlalchemy import text

    value = (await session.execute(
        text("SELECT acl_epoch FROM sys_tenant WHERE id = :t"), {"t": tenant_id})).scalar_one_or_none()
    return int(value or 0)


# ── 安全事件 ──────────────────────────────────────────────────────────────

async def record_security_event(session: AsyncSession, tenant_id: int, *, severity: str,
                                category: str, title: str, detail: dict | None = None,
                                source: str = "platform", actor_id: int | None = None,
                                actor_name: str | None = None,
                                owner_user_id: int | None = None,
                                notify: bool | None = None) -> SecurityEvent:
    """写安全事件（append-only）。severity 非法直接拒绝——台账分级是通知时限的依据。

    自动来源（上传命中/登录锁定等）此前只写台账不通知：SEC-P0/P1 的「30 分钟响应」没有
    触达手段就等于没有 SLA。默认对 P0/P1 站内信通知租户管理员；通知失败不回滚事件台账
    （审计是事实源，通知是可重试的旁路）。
    """
    if severity not in SEVERITIES:
        raise ValueError(f"非法安全事件分级 {severity!r}（允许 {SEVERITIES}）")
    row = SecurityEvent(
        id=new_id(), tenant_id=tenant_id, severity=severity, category=category[:64],
        title=title[:255], detail=detail or {}, source=source[:64], status="open",
        detected_at=_now(), owner_user_id=owner_user_id,
        actor_id=actor_id, actor_name=actor_name, data_class=2, deleted_at=None,
    )
    session.add(row)
    SECURITY_EVENTS.inc(severity, source[:64])
    if notify is None:
        notify = severity in ("SEC-P0", "SEC-P1")
    if notify:
        try:
            await notify_security_admins(session, tenant_id, row)
        except Exception:  # noqa: BLE001 — 通知通道故障不得吞掉安全事件本身
            pass
    return row


async def notify_security_admins(session: AsyncSession, tenant_id: int, event: SecurityEvent) -> int:
    """SEC-P0/P1 站内信通知所有租户管理员（§8.2 响应时限的触达手段）。"""
    from sqlalchemy import text

    from modules.notification.service import notify

    ids = [int(x) for x in (await session.execute(text(
        "SELECT DISTINCT m.user_id FROM sys_membership m "
        "JOIN sys_membership_role mr ON mr.membership_id = m.id AND mr.deleted_at IS NULL "
        "JOIN sys_role r ON r.id = mr.role_id AND r.deleted_at IS NULL "
        "WHERE m.tenant_id = :t AND m.deleted_at IS NULL AND m.status NOT IN (2, 3) "
        "AND r.code = 'tenant_admin'"), {"t": tenant_id})).scalars().all()]
    for uid in ids:
        await notify(session, tenant_id, uid, "system",
                     f"[{event.severity}] {event.title}"[:255],
                     content=f"安全事件 {event.category}，请在 30 分钟内响应（管理台 > 安全态势）",
                     ref={"obj_type": "security_event", "obj_id": str(event.id)})
    if ids:
        event.notified_at = _now()
    return len(ids)


async def list_security_events(session: AsyncSession, tenant_id: int, *, severity: str | None = None,
                               status: str | None = None, limit: int = 100) -> list[SecurityEvent]:
    conds = [SecurityEvent.tenant_id == tenant_id]
    if severity:
        conds.append(SecurityEvent.severity == severity)
    if status:
        conds.append(SecurityEvent.status == status)
    rows = (await session.execute(
        select(SecurityEvent).where(*conds).order_by(SecurityEvent.detected_at.desc())
        .limit(min(max(limit, 1), 500)))).scalars().all()
    return list(rows)


async def set_security_event_status(session: AsyncSession, tenant_id: int, event_id: int,
                                    status: str, owner_user_id: int | None = None) -> SecurityEvent | None:
    """状态流转（open→investigating→contained→closed）；只允许受控列更新。"""
    if status not in SEC_EVENT_STATUS:
        raise ValueError(f"非法安全事件状态 {status!r}")
    row = (await session.execute(
        select(SecurityEvent).where(SecurityEvent.id == event_id, SecurityEvent.tenant_id == tenant_id)
    )).scalar_one_or_none()
    if row is None:
        return None
    row.status = status
    if owner_user_id is not None:
        row.owner_user_id = owner_user_id
    now = _now()
    if status == "investigating" and row.responded_at is None:
        row.responded_at = now
    if status == "closed":
        row.closed_at = now
    return row


# ── 数据出域 ──────────────────────────────────────────────────────────────

async def record_egress(session: AsyncSession, tenant_id: int, *, actor_id: int | None,
                        actor_name: str | None, action: str, object_type: str = "file",
                        object_id: str | None = None, row_count: int = 1, data_class: int = 2,
                        destination: str = "download", labeling_applied: bool = False,
                        detail: dict | None = None) -> dict:
    """记录一次出域并返回 24h 累计（批量阈值用于提示二次确认，不作为阻断）。"""
    session.add(DataEgressEvent(
        id=new_id(), tenant_id=tenant_id, actor_id=actor_id, actor_name=actor_name,
        action=action[:64], object_type=object_type[:64], object_id=(object_id or "")[:128] or None,
        row_count=max(0, int(row_count)), data_class=int(data_class),
        destination=destination[:64], labeling_applied=bool(labeling_applied),
        detail=detail or {},
    ))
    since = _now() - timedelta(hours=24)
    totals = (await session.execute(
        select(func.coalesce(func.count(), 0), func.coalesce(func.sum(DataEgressEvent.row_count), 0))
        .where(DataEgressEvent.tenant_id == tenant_id, DataEgressEvent.actor_id == actor_id,
               DataEgressEvent.gmt_create_time >= since))).first()
    objects, rows = int(totals[0] or 0), int(totals[1] or 0)
    return {"objects_24h": objects, "rows_24h": rows,
            "requires_second_confirm": objects > EGRESS_OBJECT_THRESHOLD or rows > EGRESS_ROW_THRESHOLD}


async def list_egress(session: AsyncSession, tenant_id: int, *, action: str | None = None,
                      limit: int = 100) -> list[DataEgressEvent]:
    conds = [DataEgressEvent.tenant_id == tenant_id]
    if action:
        conds.append(DataEgressEvent.action == action)
    return list((await session.execute(
        select(DataEgressEvent).where(*conds).order_by(DataEgressEvent.gmt_create_time.desc())
        .limit(min(max(limit, 1), 500)))).scalars().all())


# 批量出域第二人确认的适用范围（白名单，防任意 key 注入）
EGRESS_CONFIRM_SCOPES = {"report.export", "bid.export", "audit.evidence_export", "file.download"}


async def issue_egress_confirm(tenant_id: int, scope: str, confirmer_id: int, *, ttl: int = 600) -> str:
    """签发一次性出域确认令牌：必须由另一位管理员本人调用（服务端记 confirmer_id）。"""
    if scope not in EGRESS_CONFIRM_SCOPES:
        raise ValueError("EGRESS.INVALID_SCOPE")
    import secrets

    from infra.cache import get_valkey

    token = secrets.token_urlsafe(24)
    await get_valkey().set(f"egress_confirm:{int(tenant_id)}:{scope}:{token}",
                           str(int(confirmer_id)), ex=max(60, int(ttl)))
    return token


async def consume_egress_confirm(tenant_id: int, scope: str, token: str, actor_id: int) -> bool:
    """消费确认令牌：一次性；确认人必须 ≠ 导出人（自审无效）。"""
    if scope not in EGRESS_CONFIRM_SCOPES or not token:
        return False
    from infra.cache import get_valkey

    v = get_valkey()
    key = f"egress_confirm:{int(tenant_id)}:{scope}:{token}"
    confirmer = await v.get(key)
    if confirmer is None or str(confirmer) == str(actor_id):
        return False
    await v.delete(key)
    return True


# ── 标识豁免（§5.4）────────────────────────────────────────────────────────

async def create_waiver(session: AsyncSession, tenant_id: int, *, artifact_type: str,
                        contract_ref: str, applied_by: int, effective_to: datetime | None,
                        note: str | None = None) -> LabelingWaiver:
    """发起豁免（待确认态）：同一 artifact_type 的旧待确认单自动作废。"""
    pending = (await session.execute(
        select(LabelingWaiver).where(LabelingWaiver.tenant_id == tenant_id,
                                     LabelingWaiver.artifact_type == artifact_type,
                                     LabelingWaiver.status == 0))).scalars().all()
    for row in pending:
        row.status = 2
        row.revoked_at = _now()
    row = LabelingWaiver(
        id=new_id(), tenant_id=tenant_id, artifact_type=artifact_type[:64],
        contract_ref=contract_ref[:255], applied_by=applied_by, status=0,
        effective_to=_as_utc(effective_to), note=note,
    )
    session.add(row)
    return row


async def confirm_waiver(session: AsyncSession, tenant_id: int, waiver_id: int,
                         legal_user_id: int) -> LabelingWaiver:
    """确认生效：确认人必须与发起人不同（双人登记），且必须有失效期。"""
    row = (await session.execute(
        select(LabelingWaiver).where(LabelingWaiver.id == waiver_id,
                                     LabelingWaiver.tenant_id == tenant_id))).scalar_one_or_none()
    if row is None:
        raise ValueError("WAIVER.NOT_FOUND")
    if row.status != 0:
        raise ValueError(f"WAIVER.STATE（当前 {row.status}，仅待确认可生效）")
    if row.applied_by == legal_user_id:
        raise ValueError("WAIVER.SELF_CONFIRM（发起人不能自审）")
    if row.effective_to is None:
        raise ValueError("WAIVER.NO_EXPIRY（豁免必须有失效期）")
    now = _now()
    if row.effective_to <= now:
        raise ValueError("WAIVER.EXPIRED_RANGE（失效期必须晚于当前时间）")
    row.legal_approved_by = legal_user_id
    row.effective_from = now
    row.status = 1
    return row


async def revoke_waiver(session: AsyncSession, tenant_id: int, waiver_id: int,
                        revoked_by: int) -> LabelingWaiver | None:
    row = (await session.execute(
        select(LabelingWaiver).where(LabelingWaiver.id == waiver_id,
                                     LabelingWaiver.tenant_id == tenant_id))).scalar_one_or_none()
    if row is None:
        return None
    row.status = 2
    row.revoked_by = revoked_by
    row.revoked_at = _now()
    return row


async def waiver_active(session: AsyncSession, tenant_id: int, artifact_type: str) -> LabelingWaiver | None:
    """有效豁免 = 已生效 + 在有效期内；撤销即时生效（下次导出即不再豁免）。"""
    now = _now()
    return (await session.execute(
        select(LabelingWaiver).where(
            LabelingWaiver.tenant_id == tenant_id,
            LabelingWaiver.artifact_type == artifact_type,
            LabelingWaiver.status == 1,
            LabelingWaiver.effective_from <= now,
            LabelingWaiver.effective_to > now,
        ).order_by(LabelingWaiver.effective_from.desc()).limit(1))).scalar_one_or_none()


async def list_waivers(session: AsyncSession, tenant_id: int) -> list[LabelingWaiver]:
    return list((await session.execute(
        select(LabelingWaiver).where(LabelingWaiver.tenant_id == tenant_id)
        .order_by(LabelingWaiver.gmt_create_time.desc()).limit(200))).scalars().all())


# ── 个人信息单独同意（PRD §8.1 C3）────────────────────────────────────────

async def has_consent(session: AsyncSession, user_id: int, consent_type: str) -> bool:
    """当前有效同意 = 该类型最近一条事件为 grant（撤回后立即失效）。

    OCR/语音转写属个人信息处理，未同意不得采集（C3）；轨迹另有 membership 版本化同意，
    本函数只覆盖 sys_consent 事件流（ocr/asr/contacts/privacy_policy）。
    """
    from sqlalchemy import text

    row = (await session.execute(text(
        "SELECT action FROM sys_consent WHERE user_id = :u AND consent_type = :t "
        "ORDER BY gmt_create_time DESC, id DESC LIMIT 1"),
        {"u": int(user_id), "t": consent_type})).first()
    return bool(row and row.action == "grant")


# ── 密码重置 ──────────────────────────────────────────────────────────────

def _reset_hash(token: str) -> str:
    return blind_index(0, f"pwd-reset:{token}")


async def issue_password_reset(session: AsyncSession, user_id: int, ip: str | None) -> str:
    """生成一次性重置令牌（只返回明文给发送通道，库内只存 HMAC）。"""
    token = secrets.token_urlsafe(32)
    session.add(SysPasswordReset(
        id=new_id(), user_id=user_id, token_hash=_reset_hash(token),
        expires_at=_now() + timedelta(minutes=PASSWORD_RESET_TTL_MIN), requested_ip=ip,
    ))
    return token


async def consume_password_reset(session: AsyncSession, token: str, new_password: str) -> int | None:
    """消费重置令牌并改密；返回 user_id，令牌无效/过期/已用返回 None。"""
    row = (await session.execute(
        select(SysPasswordReset).where(
            SysPasswordReset.token_hash == _reset_hash(token),
            SysPasswordReset.used_at.is_(None),
            SysPasswordReset.expires_at > _now(),
        ).order_by(SysPasswordReset.gmt_create_time.desc()).limit(1))).scalar_one_or_none()
    if row is None:
        return None
    from modules.identity.models import SysUser

    user = await session.get(SysUser, row.user_id)
    if user is None or user.status != 0:
        return None
    user.password_hash = hash_password(new_password)
    row.used_at = _now()
    return int(user.id)


# ── MFA 恢复码 ────────────────────────────────────────────────────────────

def _recovery_hash(user_id: int, code: str) -> str:
    return blind_index(0, f"mfa-recovery:{user_id}:{code.strip().upper()}")


async def generate_recovery_codes(session: AsyncSession, user_id: int,
                                  count: int = MFA_RECOVERY_CODE_COUNT) -> list[str]:
    """生成恢复码（明文只返回一次）；旧未用码全部作废。"""
    from sqlalchemy import delete

    await session.execute(delete(SysMfaRecoveryCode).where(
        SysMfaRecoveryCode.user_id == user_id, SysMfaRecoveryCode.used_at.is_(None)))
    codes = [secrets.token_hex(5).upper() for _ in range(count)]
    for code in codes:
        session.add(SysMfaRecoveryCode(id=new_id(), user_id=user_id,
                                       code_hash=_recovery_hash(user_id, code)))
    return codes


async def consume_recovery_code(session: AsyncSession, user_id: int, code: str) -> bool:
    row = (await session.execute(
        select(SysMfaRecoveryCode).where(
            SysMfaRecoveryCode.user_id == user_id,
            SysMfaRecoveryCode.code_hash == _recovery_hash(user_id, code),
            SysMfaRecoveryCode.used_at.is_(None),
        ).limit(1))).scalar_one_or_none()
    if row is None:
        return False
    row.used_at = _now()
    return True


async def revoke_recovery_codes(session: AsyncSession, user_id: int) -> None:
    """关闭 MFA 时一并作废恢复码（避免「关了再开」留下旧码）。"""
    from sqlalchemy import delete

    await session.execute(delete(SysMfaRecoveryCode).where(SysMfaRecoveryCode.user_id == user_id))


async def count_recovery_codes(session: AsyncSession, user_id: int) -> int:
    return int((await session.execute(
        select(func.count()).select_from(SysMfaRecoveryCode).where(
            SysMfaRecoveryCode.user_id == user_id,
            SysMfaRecoveryCode.used_at.is_(None)))).scalar_one() or 0)


# ── 密钥登记（§7.1）──────────────────────────────────────────────────────

DEFAULT_KEYS = (
    ("jwt-sign", "env:NOVA_JWT_SECRET", "platform-security"),
    ("db-field", "env:NOVA_FIELD_ENCRYPTION_KEY", "platform-security"),
    ("object-storage", "env:NOVA_S3_SECRET_KEY", "platform-ops"),
    ("backup", "file:NOVA_BACKUP_KEY_FILE", "platform-ops"),
    ("audit-anchor", "env:NOVA_AUDIT_ANCHOR_KEY", "platform-security"),
)


async def ensure_default_keys(session: AsyncSession) -> int:
    """把平台实际使用的 key 登记进注册表（幂等）：让每把 key 都有 owner 与轮换期限。

    用 ON CONFLICT 而不是「先查后插」：api/worker 多进程同时启动时后者会撞唯一键，
    导致生产启动被一次可重试的并发写成永久失败。
    """
    from sqlalchemy import text

    added = 0
    rotate_before = _now() + timedelta(days=365)
    for purpose, key_ref, owner in DEFAULT_KEYS:
        result = await session.execute(text(
            "INSERT INTO key_registry (id, purpose, key_ref, owner_role, status, rotate_before) "
            "VALUES (:id, :p, :r, :o, 'active', :rb) ON CONFLICT (purpose) DO NOTHING"),
            {"id": new_id(), "p": purpose, "r": key_ref, "o": owner, "rb": rotate_before})
        added += int(result.rowcount or 0)
    return added


async def list_keys(session: AsyncSession) -> list[KeyRegistry]:
    return list((await session.execute(select(KeyRegistry).order_by(KeyRegistry.purpose))).scalars().all())


async def register_key(session: AsyncSession, *, purpose: str, key_ref: str, owner_role: str,
                       rotate_before: datetime | None, escrow_ceremony_id: str | None = None) -> KeyRegistry:
    if not owner_role.strip():
        raise ValueError("KEY.NO_OWNER（无 owner 的 key 不允许存在）")
    row = KeyRegistry(id=new_id(), purpose=purpose[:64], key_ref=key_ref[:255],
                      owner_role=owner_role[:64], status="active",
                      rotate_before=rotate_before, escrow_ceremony_id=escrow_ceremony_id)
    session.add(row)
    return row


async def rotate_key(session: AsyncSession, key_id: int, *, rotate_before: datetime | None) -> KeyRegistry | None:
    row = await session.get(KeyRegistry, key_id)
    if row is None:
        return None
    row.last_rotated = _now()
    if rotate_before is not None:
        row.rotate_before = rotate_before
    return row


async def assert_key_registry(session: AsyncSession) -> list[str]:
    """启动/巡检断言：每个 purpose 必须有 owner；返回问题列表（生产由调用方决定拒启）。"""
    rows = await list_keys(session)
    problems = [f"{r.purpose}: owner_role 为空" for r in rows if not (r.owner_role or "").strip()]
    known = {r.purpose for r in rows}
    problems += [f"{p}: 未登记" for p, _, _ in DEFAULT_KEYS if p not in known]
    return problems


# ── MFA 管理员强制（纯函数，供 deps 与单测）─────────────────────────────

# 「审批 / 紧急止血 / Skill 收窄确认 / 密级调整 / 连接器授权」等敏感能力所在权限面。
# 自定义角色只要持有这些域的写/确认动作，同样必须绑定 MFA（§3.1 不是只针对 tenant_admin）。
_SENSITIVE_PERMISSION_DOMAINS = {"approval", "security", "ai", "ai_gov", "org", "config"}
_SENSITIVE_ACTIONS = {"write", "approve", "confirm", "admin", "execute", "*"}


def _has_sensitive_permission(permissions: dict | None) -> bool:
    for domain, actions in (permissions or {}).items():
        acts = set(actions or [])
        if domain == "*" and acts:
            return True
        if domain in _SENSITIVE_PERMISSION_DOMAINS and acts & _SENSITIVE_ACTIONS:
            return True
    return False


def mfa_enrollment_required(*, roles: list[str], mfa_enabled: bool, user_created_at: str | None,
                            grace_days: int, permissions: dict | None = None,
                            now: datetime | None = None) -> bool:
    """管理员级账号在宽限期后未绑定 MFA → 权限冻结（§3.1）。

    覆盖 `tenant_admin` 与任何持有敏感权限域（审批/止血/overlay/密级/组织）的自定义角色。
    user_created_at 为 ISO 字符串（主体缓存可 JSON 序列化）；无法解析按已过期处理（fail-closed）。
    """
    if mfa_enabled:
        return False
    if "tenant_admin" not in set(roles or []) and not _has_sensitive_permission(permissions):
        return False
    now = now or _now()
    if not user_created_at:
        return True
    try:
        created = datetime.fromisoformat(user_created_at.replace("Z", "+00:00"))
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
    except ValueError:
        return True
    return now - created > timedelta(days=max(0, int(grace_days)))
