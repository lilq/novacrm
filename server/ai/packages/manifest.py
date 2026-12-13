"""CC12 技能包 manifest：声明式包规范、静态 lint、HMAC 签名与验签。

安全口径（AI_OPEN_SOURCE_AGENT_MIGRATION_DESIGN §4.1）：
- 包只描述技能/Agent/命令/Hook/MCP/评测选择，**不含可执行代码**；
- 未知字段、`.py/.js/.sh` 等内容、L3/L4 数据类一律拒绝；
- 平台 HMAC-SHA256 签名（标准库 hashlib/hmac，零新增依赖），`approved_by ≠ author`；
- 解析是纯函数，可单测；签名密钥只从环境变量读取，缺失即 fail-closed。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass, field

MAX_MANIFEST_BYTES = 64 * 1024
PACKAGE_ID_RE = re.compile(r"^[a-z][a-z0-9_.-]{2,63}$")
VERSION_RE = re.compile(r"^(v?\d+)(\.\d+){0,2}$")
CONTENT_KEYS = ("skills", "agents", "commands", "hooks", "mcp", "evals")
TOP_KEYS = {"package_id", "version", "name", "description", "author", "approved_by",
            "compatible", "contents", "permissions", "changelog"}
EFFECTS = ("READ", "CONFIRM_WRITE")
DATA_CLASSES = ("L0", "L1", "L2")
_CODE_SUFFIXES = (".py", ".js", ".ts", ".sh", ".exe", ".bat", ".ps1", ".so", ".dll")


class PackageManifestError(ValueError):
    pass


@dataclass
class PackageManifest:
    package_id: str
    version: str
    name: str
    author: str
    approved_by: str
    compatible: str
    contents: dict = field(default_factory=dict)
    permissions: dict = field(default_factory=dict)
    description: str = ""
    changelog: str = ""

    def canonical(self) -> dict:
        return {
            "package_id": self.package_id, "version": self.version, "name": self.name,
            "author": self.author, "approved_by": self.approved_by,
            "compatible": self.compatible, "contents": self.contents,
            "permissions": self.permissions, "description": self.description,
            "changelog": self.changelog,
        }

    def sha(self) -> str:
        raw = json.dumps(self.canonical(), ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def package_signing_key() -> bytes:
    key = os.environ.get("NOVA_PACKAGE_HMAC_KEY", "")
    if not key:
        raise PackageManifestError("NOVA_PACKAGE_HMAC_KEY 未配置：包签名/验签 fail-closed")
    return key.encode("utf-8")


def sign_manifest(manifest_sha: str) -> str:
    return hmac.new(package_signing_key(), manifest_sha.encode(), hashlib.sha256).hexdigest()


def verify_signature(manifest_sha: str, signature: str) -> bool:
    try:
        return hmac.compare_digest(sign_manifest(manifest_sha), signature or "")
    except PackageManifestError:
        return False


def _str(value: object, name: str, *, limit: int = 200) -> str:
    text = str(value or "").strip()
    if not text:
        raise PackageManifestError(f"{name} 不能为空")
    if len(text) > limit:
        raise PackageManifestError(f"{name} 超过 {limit} 字")
    return text


def _str_list(value: object, name: str, *, limit: int = 50) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
        raise PackageManifestError(f"{name} 必须是字符串列表")
    if len(value) > limit:
        raise PackageManifestError(f"{name} 最多 {limit} 项")
    for item in value:
        if item.lower().endswith(_CODE_SUFFIXES):
            raise PackageManifestError(f"{name} 含可执行文件 {item}（包必须是声明式）")
    return [x.strip() for x in value]


def parse_manifest(data: object) -> PackageManifest:
    if not isinstance(data, dict):
        raise PackageManifestError("manifest 必须是对象")
    unknown = set(data) - TOP_KEYS
    if unknown:
        raise PackageManifestError(f"manifest 未知字段：{sorted(unknown)}")
    raw = json.dumps(data, ensure_ascii=False)
    if len(raw.encode("utf-8")) > MAX_MANIFEST_BYTES:
        raise PackageManifestError(f"manifest 超过 {MAX_MANIFEST_BYTES} 字节")
    package_id = _str(data.get("package_id"), "package_id", limit=64)
    if not PACKAGE_ID_RE.match(package_id):
        raise PackageManifestError("package_id 只允许小写字母/数字/._-，3-64 位")
    version = _str(data.get("version"), "version", limit=32)
    if not VERSION_RE.match(version):
        raise PackageManifestError("version 形态非法（v1 / 1.2.3）")
    contents = data.get("contents")
    if not isinstance(contents, dict) or not contents:
        raise PackageManifestError("contents 不能为空")
    unknown_c = set(contents) - set(CONTENT_KEYS)
    if unknown_c:
        raise PackageManifestError(f"contents 未知字段：{sorted(unknown_c)}")
    parsed_contents = {k: _str_list(v, f"contents.{k}") for k, v in contents.items()}
    permissions = data.get("permissions") or {}
    if not isinstance(permissions, dict):
        raise PackageManifestError("permissions 必须是对象")
    max_effect = str(permissions.get("max_effect") or "READ").upper()
    if max_effect not in EFFECTS:
        raise PackageManifestError(f"permissions.max_effect 只允许 {EFFECTS}（AUTO_WRITE 永不开放）")
    classes = permissions.get("data_classes") or ["L0", "L1", "L2"]
    if not isinstance(classes, list) or any(str(c).upper() not in DATA_CLASSES for c in classes):
        raise PackageManifestError("permissions.data_classes 只允许 L0/L1/L2（L3/L4 禁止入包）")
    author = _str(data.get("author"), "author", limit=64)
    approved_by = _str(data.get("approved_by"), "approved_by", limit=64)
    if author == approved_by:
        raise PackageManifestError("approved_by 必须不同于 author（maker-checker）")
    return PackageManifest(
        package_id=package_id, version=version,
        name=_str(data.get("name"), "name", limit=100),
        author=author, approved_by=approved_by,
        compatible=_str(data.get("compatible"), "compatible", limit=32),
        contents=parsed_contents,
        permissions={"max_effect": max_effect,
                      "data_classes": [str(c).upper() for c in classes]},
        description=str(data.get("description") or "")[:500],
        changelog=str(data.get("changelog") or "")[:1000],
    )


def lint_manifest(data: object) -> dict:
    """静态 lint：返回 {ok, manifest?, sha?, errors[]}（供审核/导入 API 使用）。"""
    try:
        manifest = parse_manifest(data)
        return {"ok": True, "manifest": manifest.canonical(), "sha": manifest.sha(),
                "errors": []}
    except PackageManifestError as exc:
        return {"ok": False, "manifest": None, "sha": None, "errors": [str(exc)]}


__all__ = ["MAX_MANIFEST_BYTES", "CONTENT_KEYS", "PackageManifestError", "PackageManifest",
           "parse_manifest", "lint_manifest", "sign_manifest", "verify_signature",
           "package_signing_key"]
