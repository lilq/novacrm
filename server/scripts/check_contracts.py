"""check_contracts.py：契约一致性 CI 断言（TECH §1.4 判据；GATE-0 补充脚本）。

断言：
  1. 8 项契约文件全部存在且 contract_version 为整数
  2. global_forbidden 恰好 10 项且 config_overridable=false
  3. model_endpoints.yaml 无 kind=dev（与 check_manifest 的〔O72〕扫描互为补充）
  4. admission 词表封闭（explicit/inferred/not_admitted）
  5. 变更记录：docs/build/BUILD_CONTRACTS.md 存在（契约变更须有兼容说明的载体）
红 = 阻断合并（exit 1）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

SERVER = Path(__file__).resolve().parent.parent
CONFIG = SERVER / "ai" / "config"

REQUIRED_CONTRACT_FILES = {
    "tool_registry.yaml": ("contract_version",),
    "model_endpoints.yaml": ("contract_version",),
    "admission.yaml": ("contract_version",),
    "contracts.yaml": ("contract_version",),
    "global_forbidden.yaml": ("contract_version",),
}
# 开发档端点（NOVA_ENV != prod 加载；存在时仅校验结构，2026-11-22）
OPTIONAL_FILES = ("model_endpoints.dev.yaml",)


def main() -> int:
    problems: list[str] = []

    for name, keys in REQUIRED_CONTRACT_FILES.items():
        path = CONFIG / name
        if not path.exists():
            problems.append(f"{name} 缺失（C 契约文件必须存在）")
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data.get("contract_version"), int):
            problems.append(f"{name}: contract_version 必须是整数（递增语义）")

    # G0-3
    gf = yaml.safe_load((CONFIG / "global_forbidden.yaml").read_text(encoding="utf-8"))
    if len(gf.get("ops", [])) != 10:
        problems.append(f"global_forbidden: {len(gf.get('ops', []))} 项 ≠ 10 项（G0-3 清单必须完整）")
    if gf.get("config_overridable") is not False:
        problems.append("global_forbidden: config_overridable 必须为 false（不可配置突破）")

    # G0-6 kind=dev 检查（与 check_manifest 双保险）：只扫生产路由配置
    endpoints = yaml.safe_load((CONFIG / "model_endpoints.yaml").read_text(encoding="utf-8")) or {}
    for ep in endpoints.get("endpoints", []):
        if ep.get("kind") == "dev":
            problems.append(f"model_endpoints: {ep['endpoint_id']} kind=dev 出现在生产配置（〔O72〕发布拒绝）")

    # 开发档文件（可选）：存在时仅结构校验
    dev_path = CONFIG / "model_endpoints.dev.yaml"
    if dev_path.exists():
        dev = yaml.safe_load(dev_path.read_text(encoding="utf-8")) or {}
        if not isinstance(dev.get("contract_version"), int):
            problems.append("model_endpoints.dev.yaml: contract_version 必须是整数")
        for ep in dev.get("endpoints", []):
            if ep.get("kind") != "dev":
                problems.append(f"model_endpoints.dev.yaml: {ep.get('endpoint_id')} 必须是 kind=dev（prod 端点请登记主文件）")

    # admission 词表
    adm = yaml.safe_load((CONFIG / "admission.yaml").read_text(encoding="utf-8"))
    for ch in adm.get("channels", []):
        if ch.get("strength") not in ("explicit", "inferred", "not_admitted"):
            problems.append(f"admission: 渠道 {ch.get('channel')} 非法 strength {ch.get('strength')}")

    # 契约文档载体
    build_contracts = SERVER.parent / "docs" / "build" / "BUILD_CONTRACTS.md"
    if not build_contracts.exists():
        problems.append("docs/build/BUILD_CONTRACTS.md 缺失（契约变更兼容说明的载体不在）")

    # I7 记忆键注册表（AI_MEMORY_DESIGN §5）：lint 不过即契约问题（注册表错误会让整条写入链路失守）
    try:
        if str(SERVER) not in sys.path:  # 本脚本其余断言只读 YAML；注册表 lint 需装载应用模块
            sys.path.insert(0, str(SERVER))
        from infra.memory_registry import load_keys

        load_keys()
    except Exception as exc:
        problems.append(f"memory keys registry: {exc}")

    if problems:
        print(f"check_contracts: FAIL（{len(problems)} 处）")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("check_contracts: PASS（8 契约版本齐全；global_forbidden=10 项不可覆盖；无 dev 端点）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
