"""CC12 技能包（声明式行业包）：manifest、注册/审核/安装、租户准入。"""
from ai.packages.manifest import (PackageManifest, PackageManifestError, lint_manifest,
                                  parse_manifest, sign_manifest, verify_signature)
from ai.packages.service import (PackageError, approve_package, get_package_detail,
                                 install_package, installed_patterns, list_packages,
                                 register_package, rollback_package, skill_matches,
                                 uninstall_package)

__all__ = ["PackageManifest", "PackageManifestError", "PackageError", "lint_manifest",
           "parse_manifest", "sign_manifest", "verify_signature", "register_package",
           "approve_package", "install_package", "uninstall_package", "rollback_package",
           "list_packages", "get_package_detail", "installed_patterns", "skill_matches"]
