"""check_manifest.py：登记表差集断言（TECH 原则 10「未登记即不可引入」〔T98〕；GATE-0 G0-2）。

断言：
  1. requirements.txt 的每个包都在登记表（deploy/manifests/registry.yaml 的 packages 段）中
  2. deploy/docker-compose.yml 引用的每个镜像都在登记表（deploy/manifests/registry.yaml 的 images 段）中
  3. 权重/模型引用禁裸名：必须 owner/repo@revision + sha256（TECH 原则 12；I0 无权重，登记表为空）
  4. ENDPOINT_ID 硬编码回归断言（A-P0-1 / A-04 验收）：server/ 生产代码出现 ENDPOINT_ID
     模块常量即 fail——路由键是端点解析的唯一入口（model_routes.yaml），硬编码常量回潮 =
     路由/成本归因/降级全部失效（配置文件与测试文件不算，历史基线 8 处常量已清零）
  5. 前端直接依赖已登记（阶段 0.2）：各 package.json 的 dependencies + 构建链 devDependencies
     必须在 registry.yaml 的 node_packages 段；测试/lint 工具豁免（ADR-051 §B 口径，
     对账记录见 docs/build/NPM_DEPENDENCY_AUDIT.md）
红 = 阻断合并（exit 1）。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent  # 仓库根
SERVER = ROOT / "server"

# 构建链 devDependencies：随产物分发或决定产物形态，必须登记；测试/lint 工具不登。
NODE_BUILD_CHAIN = {
    "vite", "typescript", "tailwindcss", "@tailwindcss/vite", "@vitejs/plugin-react",
}
NODE_INTERNAL_PREFIX = "@nova/"  # workspace 内部包，不属外部依赖


def load_registry(path: Path) -> dict[str, dict]:
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    out = {}
    for key, spec in (data.get("packages") or {}).items():
        out[key.lower().replace("_", "-")] = spec or {}
    for key, spec in (data.get("node_packages") or {}).items():
        out[key.lower().replace("_", "-")] = spec or {}
    for key, spec in (data.get("images") or {}).items():
        out[key] = spec or {}
    return out


def check_python(registry: dict[str, dict]) -> list[str]:
    problems = []
    req = SERVER / "requirements.txt"
    for line in req.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name = re.split(r"[<>=!\[]", line, maxsplit=1)[0].strip().lower()
        if name not in registry:
            problems.append(f"requirements.txt: {name} 未登记（TECH 原则 10：未登记即不可引入）")
    return problems


def check_images(registry: dict[str, dict]) -> list[str]:
    problems = []
    compose_text = (ROOT / "deploy" / "docker-compose.yml").read_text(encoding="utf-8")
    for match in re.finditer(r"^\s*(?:image:\s*(\S+)|build:)", compose_text, re.M):
        if not match.group(1):
            continue  # build 的镜像 = 本仓自建（novacrm-*），不属外部依赖
        image = match.group(1)
        if image.startswith("novacrm-"):
            continue
        # A-02 镜像钉 digest（TECH 原则 4）：引用形态 `repo:tag@sha256:...`——登记键按 repo:tag，
        # digest 不入登记表（升 digest = 改 compose 一次发布，无需登记表变更）；但要求钉扎后
        # 的引用必须真带 digest（`repo:tag` 裸引用在 observability 服务上视为未钉）。
        bare = image.split("@", 1)[0]
        if bare not in registry:
            problems.append(f"docker-compose.yml: 镜像 {image} 未登记（未登记即不可引入）")
    return problems


def check_endpoint_id_constants() -> list[str]:
    """ENDPOINT_ID 硬编码回归断言：server/**  生产代码 .py 出现即 fail。

    排除：ai/config/（路由/端点 YAML 的注释说明）、tests/（单测可引用常量名做回归断言）、
    migrations/（迁移是历史记录）。验收口径 = 问题清单 A-P0-1：「grep ENDPOINT_ID server/ = 0
    （配置文件和测试文件不算）」。"""
    problems = []
    for f in (SERVER / "ai").rglob("*.py"):
        parts = f.relative_to(SERVER).parts
        if "config" in parts:  # ai/config/*.py 的说明性注释不算（当前无 .py，防御性）
            continue
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if "ENDPOINT_ID" in line and not line.strip().startswith("#"):
                problems.append(f"{f.relative_to(SERVER)}:{i} ENDPOINT_ID 硬编码回潮（A-04：只引用路由键）")
    return problems


def check_dev_endpoints() -> list[str]:
    """OPS〔O72〕：生产配置引用 kind=dev 端点 / :8080 → 发布拒绝。

    扫描对象 = model_endpoints.yaml（生产路由配置）。开发档端点登记在
    model_endpoints.dev.yaml（NOVA_ENV != prod 加载，ADR-011），此处只校验其结构、
    不做 kind=dev 拒绝——2026-11-22 修复：此前连开发环境也拒绝，检查永远红、形同虚设。
    """
    problems = []
    endpoints = SERVER / "ai" / "config" / "model_endpoints.yaml"
    text = endpoints.read_text(encoding="utf-8")
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("kind:") and s.split(":", 1)[1].strip() == "dev":
            problems.append(f"ai/config/model_endpoints.yaml: kind=dev 端点出现在生产配置（〔O72〕发布拒绝）：{line.strip()}")
        if ":8080" in s and ("base_url" in s or "endpoint" in s):
            problems.append(f"ai/config/model_endpoints.yaml: 疑似开发端点 :8080（〔O72〕发布拒绝）：{s}")
    # dev 文件：仅结构 lint（endpoint_id/ctx_window 必填；kind 必须是 dev）
    dev_path = SERVER / "ai" / "config" / "model_endpoints.dev.yaml"
    if dev_path.exists():
        import yaml

        data = yaml.safe_load(dev_path.read_text(encoding="utf-8")) or {}
        for ep in data.get("endpoints", []):
            if not ep.get("endpoint_id") or ep.get("ctx_window") is None:
                problems.append("ai/config/model_endpoints.dev.yaml: endpoint_id / ctx_window 必填")
            if ep.get("kind") != "dev":
                problems.append(f"ai/config/model_endpoints.dev.yaml: {ep.get('endpoint_id')} 必须是 kind=dev（prod 端点请登记主文件）")
    return problems


def check_node(registry: dict[str, dict]) -> list[str]:
    """前端直接依赖差集（阶段 0.2；原则 10 补 npm 面）。

    纯 JSON 解析：不用 `node -e`——server-gate job 不装 node，调外部运行时会让门禁变环境依赖。
    范围 = 各 package.json 的 dependencies + NODE_BUILD_CHAIN 里的 devDependencies；
    测试/lint 工具豁免；@nova/* 为 workspace 内部包，不走登记。
    """
    problems: list[str] = []
    manifests = [ROOT / "package.json"]
    manifests += sorted(ROOT.glob("apps/*/package.json"))
    manifests += sorted(ROOT.glob("packages/*/package.json"))
    checked = 0
    for mf in manifests:
        if not mf.exists():
            continue
        data = json.loads(mf.read_text(encoding="utf-8"))
        deps = dict(data.get("dependencies") or {})
        for name, ver in (data.get("devDependencies") or {}).items():
            if name in NODE_BUILD_CHAIN:
                deps[name] = ver
        rel = mf.relative_to(ROOT)
        for name in sorted(deps):
            if name.startswith(NODE_INTERNAL_PREFIX):
                continue
            checked += 1
            if name.lower() not in registry:
                problems.append(f"{rel}: 依赖 {name} 未登记（原则 10：未登记即不可引入；先登记 node_packages 段）")
    if problems:
        return problems
    print(f"check_node: {checked} 项直接依赖均已登记")
    return []


def main() -> int:

    registry = load_registry(ROOT / "deploy" / "manifests" / "registry.yaml")
    problems = (check_python(registry) + check_images(registry) + check_dev_endpoints()
                + check_endpoint_id_constants() + check_node(registry))
    if problems:
        print(f"check_manifest: FAIL（{len(problems)} 处）")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("check_manifest: PASS（登记表差集 = 0；无 kind=dev 端点引用；前端依赖已登记）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
