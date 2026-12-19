"""CC12 技能包服务：注册/审核/安装/卸载/回滚 + 租户技能准入。

- 版本不可变：同 package_id+version 不允许覆盖；
- 审核必须验签 + approved_by ≠ author + eval_gate_id（G1 证据）；
- 安装 = 收窄：包 permissions.max_effect 不得高于租户 overlay 上限；
- 卸载/回滚只改安装状态，不删除版本（审计可回溯）。
"""
from __future__ import annotations

from fnmatch import fnmatch

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ai.contracts import EFFECT_ORDER
from ai.packages.manifest import (PackageManifest, PackageManifestError, parse_manifest,
                                  sign_manifest, verify_signature)
from ai.packages.models import AiPackage, AiPackageInstall, AiPackageVersion
from infra.snowflake import new_id

PLATFORM_TENANT = 0


class PackageError(Exception):
    pass


async def register_package(session: AsyncSession, *, tenant_id: int, data: dict,
                           actor_id: int, actor_name: str) -> dict:
    manifest = parse_manifest(data)
    sha = manifest.sha()
    try:
        signature = sign_manifest(sha)
    except PackageManifestError as exc:
        raise PackageError(str(exc)) from exc
    row = (await session.execute(select(AiPackage).where(
        AiPackage.tenant_id == tenant_id,
        AiPackage.package_id == manifest.package_id))).scalars().first()
    if row is None:
        row = AiPackage(id=new_id(), tenant_id=tenant_id, package_id=manifest.package_id,
                        name=manifest.name, author=manifest.author, status="draft",
                        description=manifest.description,
                        creator_id=actor_id, creator_name=actor_name)
        session.add(row)
    dup = (await session.execute(select(AiPackageVersion).where(
        AiPackageVersion.tenant_id == tenant_id,
        AiPackageVersion.package_id == manifest.package_id,
        AiPackageVersion.package_version == manifest.version))).scalars().first()
    if dup is not None:
        raise PackageError(f"版本 {manifest.package_id}@{manifest.version} 已存在（不可变）")
    version = AiPackageVersion(
        id=new_id(), tenant_id=tenant_id, package_id=manifest.package_id,
        package_version=manifest.version, manifest=manifest.canonical(), manifest_sha=sha,
        signature=signature, changelog=manifest.changelog,
        creator_id=actor_id, creator_name=actor_name)
    session.add(version)
    row.latest_version = manifest.version
    await session.flush()
    return {"package_id": manifest.package_id, "version": manifest.version,
            "manifest_sha": sha, "signature": signature, "status": row.status}


async def approve_package(session: AsyncSession, *, tenant_id: int, package_id: str,
                          version: str, approver: str, eval_gate_id: str,
                          actor_id: int, actor_name: str) -> dict:
    pkg = await _get_package(session, tenant_id, package_id)
    ver = await _get_version(session, tenant_id, package_id, version)
    manifest = parse_manifest(ver.manifest)
    if manifest.approved_by != approver:
        raise PackageError("approver 与 manifest.approved_by 不一致（审核人必须实名）")
    if manifest.author == approver:
        raise PackageError("approved_by 不得等于 author（maker-checker）")
    if not verify_signature(ver.manifest_sha, ver.signature):
        raise PackageError("包签名校验失败（manifest 被篡改或密钥不匹配）")
    if not eval_gate_id:
        raise PackageError("approved 前必须提供 eval_gate_id（G1 证据）")
    # 内容引用校验：Hook 必须是平台已注册函数；MCP 必须是平台已审批 server（声明式包不得夹带私有实现）
    hooks = list((manifest.contents or {}).get("hooks") or [])
    if hooks:
        from ai.hooks.registry import registered_hooks

        unknown = [h for h in hooks if h not in registered_hooks()]
        if unknown:
            raise PackageError(f"包引用了未注册 Hook：{unknown}（只允许平台已注册函数）")
    mcp_names = list((manifest.contents or {}).get("mcp") or [])
    if mcp_names:
        try:
            approved = set((await session.execute(text(
                "SELECT name FROM ai_mcp_server WHERE status = 'approved'"))).scalars().all())
        except Exception as exc:  # noqa: BLE001 —— 校验面不可用即拒绝（fail-closed）
            raise PackageError(f"无法校验 MCP server 审批状态：{type(exc).__name__}") from exc
        missing = [m for m in mcp_names if m not in approved]
        if missing:
            raise PackageError(f"包引用了未审批 MCP server：{missing}")
    ver.eval_gate_id = eval_gate_id
    pkg.status = "approved"
    pkg.approved_by = approver
    pkg.modifier_id, pkg.modifier_name = actor_id, actor_name
    await session.flush()
    return {"package_id": package_id, "version": version, "status": "approved",
            "eval_gate_id": eval_gate_id}


async def install_package(session: AsyncSession, *, tenant_id: int, package_id: str,
                          version: str | None, actor_id: int, actor_name: str,
                          tenant_max_effect: str = "CONFIRM_WRITE") -> dict:
    if tenant_id == PLATFORM_TENANT:
        raise PackageError("平台租户不能安装包（平台只发布）")
    pkg, owner = await _get_package_any(session, tenant_id, package_id)
    if pkg.status != "approved":
        raise PackageError(f"包 {package_id} 未批准（status={pkg.status}）")
    ver = await _get_version(session, owner, package_id, version or pkg.latest_version or "")
    manifest = parse_manifest(ver.manifest)
    if not verify_signature(ver.manifest_sha, ver.signature):
        raise PackageError("包签名校验失败（拒绝安装）")
    pkg_effect = manifest.permissions.get("max_effect", "READ")
    if EFFECT_ORDER.get(pkg_effect, 0) > EFFECT_ORDER.get(tenant_max_effect, 0):
        raise PackageError(f"包 effect={pkg_effect} 高于租户上限 {tenant_max_effect}（安装不能放宽）")
    row = (await session.execute(select(AiPackageInstall).where(
        AiPackageInstall.tenant_id == tenant_id,
        AiPackageInstall.package_id == package_id))).scalars().first()
    if row is None:
        row = AiPackageInstall(id=new_id(), tenant_id=tenant_id, package_id=package_id,
                               installed_version=ver.package_version, status="installed", granted_by=actor_id,
                               creator_id=actor_id, creator_name=actor_name)
        session.add(row)
    else:
        row.installed_version = ver.package_version
        row.status = "installed"
        row.revoked_at = None
        row.granted_by = actor_id
        row.modifier_id, row.modifier_name = actor_id, actor_name
    await session.flush()
    return {"package_id": package_id, "version": ver.package_version, "status": "installed"}


async def uninstall_package(session: AsyncSession, *, tenant_id: int, package_id: str,
                            actor_id: int, actor_name: str) -> dict:
    row = await _get_install(session, tenant_id, package_id)
    from datetime import datetime, timezone

    row.status = "revoked"
    row.revoked_at = datetime.now(timezone.utc)
    row.modifier_id, row.modifier_name = actor_id, actor_name
    await session.flush()
    return {"package_id": package_id, "status": "revoked"}


async def rollback_package(session: AsyncSession, *, tenant_id: int, package_id: str,
                           actor_id: int, actor_name: str) -> dict:
    """回滚到上一版本（按版本创建时间倒序取第二个）。"""
    _pkg, owner = await _get_package_any(session, tenant_id, package_id)
    rows = (await session.execute(select(AiPackageVersion).where(
        AiPackageVersion.tenant_id == owner,
        AiPackageVersion.package_id == package_id)
        .order_by(AiPackageVersion.gmt_create_time.desc()))).scalars().all()
    if len(rows) < 2:
        raise PackageError("没有可回滚的上一版本")
    return await install_package(session, tenant_id=tenant_id, package_id=package_id,
                                 version=rows[1].package_version, actor_id=actor_id,
                                 actor_name=actor_name)


async def list_packages(session: AsyncSession, tenant_id: int) -> list[dict]:
    rows = (await session.execute(select(AiPackage).where(
        AiPackage.tenant_id.in_([PLATFORM_TENANT, tenant_id]),
        AiPackage.deleted_at.is_(None)).order_by(AiPackage.package_id))).scalars().all()
    installs = {r.package_id: r for r in (await session.execute(select(AiPackageInstall).where(
        AiPackageInstall.tenant_id == tenant_id))).scalars().all()}
    return [{
        "package_id": r.package_id, "name": r.name, "author": r.author,
        "status": r.status, "latest_version": r.latest_version,
        "description": r.description, "platform": r.tenant_id == PLATFORM_TENANT,
        "installed": (installs.get(r.package_id).status == "installed"
                      if installs.get(r.package_id) else False),
        "installed_version": (installs.get(r.package_id).installed_version
                              if installs.get(r.package_id) else None),
    } for r in rows]


async def get_package_detail(session: AsyncSession, tenant_id: int,
                             package_id: str) -> dict:
    pkg, owner = await _get_package_any(session, tenant_id, package_id)
    versions = (await session.execute(select(AiPackageVersion).where(
        AiPackageVersion.tenant_id == owner,
        AiPackageVersion.package_id == package_id)
        .order_by(AiPackageVersion.gmt_create_time.desc()))).scalars().all()
    install = (await session.execute(select(AiPackageInstall).where(
        AiPackageInstall.tenant_id == tenant_id,
        AiPackageInstall.package_id == package_id))).scalars().first()
    return {"package_id": pkg.package_id, "name": pkg.name, "status": pkg.status,
            "latest_version": pkg.latest_version, "description": pkg.description,
            "installed": bool(install and install.status == "installed"),
            "installed_version": install.installed_version if install else None,
            "versions": [{"version": v.package_version, "manifest_sha": v.manifest_sha,
                          "signature": v.signature[:16] + "…",
                          "eval_gate_id": v.eval_gate_id,
                          "manifest": v.manifest} for v in versions]}


async def _installed_contents(session: AsyncSession, tenant_id: int) -> list[dict]:
    """租户已安装且包仍为 approved 的 manifest 列表（平台包/租户包都可能）。"""
    rows = (await session.execute(select(AiPackageInstall).where(
        AiPackageInstall.tenant_id == tenant_id,
        AiPackageInstall.status == "installed"))).scalars().all()
    out: list[dict] = []
    for row in rows:
        ver = None
        for owner in (tenant_id, PLATFORM_TENANT):
            pkg = (await session.execute(select(AiPackage).where(
                AiPackage.tenant_id == owner,
                AiPackage.package_id == row.package_id,
                AiPackage.status == "approved",
                AiPackage.deleted_at.is_(None)))).scalars().first()
            if pkg is None:
                continue
            ver = (await session.execute(select(AiPackageVersion).where(
                AiPackageVersion.tenant_id == owner,
                AiPackageVersion.package_id == row.package_id,
                AiPackageVersion.package_version == row.installed_version))).scalars().first()
            if ver is not None:
                break
        if ver is not None:
            out.append(dict(ver.manifest or {}))
    return out


async def installed_patterns(session: AsyncSession, tenant_id: int) -> list[str]:
    """租户已安装且包仍为 approved 的技能内容模式（供 loader 准入）。"""
    patterns: list[str] = []
    for manifest in await _installed_contents(session, tenant_id):
        patterns.extend((manifest.get("contents") or {}).get("skills") or [])
    return patterns


async def installed_commands(session: AsyncSession, tenant_id: int) -> list[dict]:
    """CC12：已安装包声明的 Copilot 快捷指令（声明式；只返回命令名与来源包）。"""
    out: list[dict] = []
    for manifest in await _installed_contents(session, tenant_id):
        for cmd in (manifest.get("contents") or {}).get("commands") or []:
            out.append({"package_id": str(manifest.get("package_id") or ""),
                        "command": str(cmd)})
    return out


async def retire_package(session: AsyncSession, *, tenant_id: int, package_id: str,
                         actor_id: int, actor_name: str, reason: str = "") -> dict:
    """平台/租户包退役：包转 retired，已安装租户回退到上一版本（无上一版则撤销安装）。

    平台包只允许平台租户（tenant_id=0）退役；租户包由租户管理员退役。
    """
    from datetime import datetime, timezone

    from infra.audit_chain import audit_write

    pkg, _owner = await _get_package_any(session, tenant_id, package_id)
    if pkg.tenant_id == PLATFORM_TENANT and tenant_id != PLATFORM_TENANT:
        raise PackageError("平台包只能由平台运营退役")
    versions = (await session.execute(select(AiPackageVersion).where(
        AiPackageVersion.tenant_id == pkg.tenant_id,
        AiPackageVersion.package_id == package_id)
        .order_by(AiPackageVersion.gmt_create_time.desc()))).scalars().all()
    previous = versions[1] if len(versions) > 1 else None
    pkg.status = "retired"
    pkg.modifier_id, pkg.modifier_name = actor_id, actor_name
    installs = (await session.execute(select(AiPackageInstall).where(
        AiPackageInstall.package_id == package_id,
        AiPackageInstall.status == "installed"))).scalars().all()
    rolled, revoked = 0, 0
    for ins in installs:
        if previous is not None:
            ins.installed_version = previous.package_version
            ins.modifier_id, ins.modifier_name = actor_id, actor_name
            rolled += 1
        else:
            ins.status = "revoked"
            ins.revoked_at = datetime.now(timezone.utc)
            revoked += 1
    await audit_write(session, tenant_id, category="AI", action="package.retire",
                      actor_id=actor_id, actor_name=actor_name,
                      target_type="ai_package", target_id=package_id,
                      after={"status": "retired", "rolled_back": rolled,
                             "revoked": revoked, "reason": reason[:200]})
    await session.flush()
    return {"package_id": package_id, "status": "retired",
            "rolled_back_installs": rolled, "revoked_installs": revoked,
            "fallback_version": previous.package_version if previous else None}


def skill_matches(patterns: list[str], skill_id: str) -> bool:
    return any(fnmatch(skill_id, p) for p in patterns)


async def _get_package_any(session: AsyncSession, tenant_id: int,
                           package_id: str) -> tuple[AiPackage, int]:
    """优先租户自有包，其次平台包；返回 (包行, 版本归属 tenant_id)。"""
    for owner in (tenant_id, PLATFORM_TENANT):
        row = (await session.execute(select(AiPackage).where(
            AiPackage.tenant_id == owner, AiPackage.package_id == package_id,
            AiPackage.deleted_at.is_(None)))).scalars().first()
        if row is not None:
            return row, owner
    raise PackageError(f"包不存在：{package_id}")


async def _get_package(session: AsyncSession, tenant_id: int, package_id: str) -> AiPackage:
    row = (await session.execute(select(AiPackage).where(
        AiPackage.tenant_id == tenant_id, AiPackage.package_id == package_id,
        AiPackage.deleted_at.is_(None)))).scalars().first()
    if row is None:
        raise PackageError(f"包不存在：{package_id}")
    return row


async def _get_version(session: AsyncSession, tenant_id: int, package_id: str,
                       version: str) -> AiPackageVersion:
    row = (await session.execute(select(AiPackageVersion).where(
        AiPackageVersion.tenant_id == tenant_id,
        AiPackageVersion.package_id == package_id,
        AiPackageVersion.package_version == version))).scalars().first()
    if row is None:
        raise PackageError(f"包版本不存在：{package_id}@{version}")
    return row


async def _get_install(session: AsyncSession, tenant_id: int,
                       package_id: str) -> AiPackageInstall:
    row = (await session.execute(select(AiPackageInstall).where(
        AiPackageInstall.tenant_id == tenant_id,
        AiPackageInstall.package_id == package_id))).scalars().first()
    if row is None:
        raise PackageError(f"租户未安装包：{package_id}")
    return row


__all__ = ["PackageError", "PLATFORM_TENANT", "register_package", "approve_package",
           "install_package", "uninstall_package", "rollback_package", "retire_package",
           "list_packages", "get_package_detail", "installed_patterns", "installed_commands",
           "skill_matches", "PackageManifest"]
