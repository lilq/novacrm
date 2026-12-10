"""双端页面能力矩阵机检（阶段 0.1 / TECH §9〔R6〕）。

问题背景：C-R10「双端 1:1」此前只有 aiui 组件级机检（check_component_parity.py），
页面级始终靠人看——「屏都在、但某个动作没接」这类缺口查不出来，README 的「双端 1:1」
无法举证。本脚本以 docs/build/page_parity.yaml 为唯一登记表，做六段断言：

  1) 路由登记闭合：web App.tsx 的每条路由在表中恰好一行；表中不得有幽灵路由；
  2) 屏幕真实存在：parity=full/read_only 的 mobile_screens 必须已在 mobile App.tsx 注册；
     parity=missing 必须 mobile_screens 为空且 open_gap: true（缺口显式化，不能偷偷留）；
  3) 可达性闭包：tab/workbench/all_features 必须在对应入口出现（防止「注册了但进不去」），
     nested/dialog 必须声明 entry 且 entry 是本表某个屏或基础设施屏；
  4) 豁免有据：read_only / desktop_only 必须引用 exemptions 里的〔R6〕条目；
  5) 无孤儿屏：已注册的栈屏/Tab（除 MainTabs、AllFeatures 两个基础设施）都要被矩阵引用；
  6) 动作缺口定级（阶段 4.1）：每条 actions_gap 必须在 actions_level 登记
     view_readonly / desktop_only / planned 之一；desktop_only 须有 exempt_ref——
     杜绝「登记了缺口但没人定级」的静默遗留。

用法：python scripts/check_page_parity.py（纯静态解析，不依赖 TS 工具链）
红 = 阻断合并。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

SERVER = Path(__file__).resolve().parent.parent          # server/
REPO = SERVER.parent                                       # 仓库根
MATRIX = REPO / "docs" / "build" / "page_parity.yaml"
WEB_APP = REPO / "apps" / "web" / "src" / "App.tsx"
MOBILE_APP = REPO / "apps" / "mobile" / "App.tsx"
ALL_FEATURES = REPO / "apps" / "mobile" / "src" / "screens" / "AllFeaturesScreen.tsx"
WORKBENCH = REPO / "apps" / "mobile" / "src" / "screens" / "WorkbenchScreen.tsx"

PARITY = {"full", "read_only", "desktop_only", "missing", "embedded"}
DISCOVERY = {"tab", "workbench", "all_features", "nested", "dialog", "pre_auth", "embedded"}
# 阶段 4.1：动作缺口必须逐条定级，不允许「登记了但没人管」
#   view_readonly = 本端已提供同能力只读查看；desktop_only = 维护类交互按〔R6〕豁免（须 exempt_ref）；
#   planned = 真缺且无豁免依据，排进后续波次（缺口保持可见）
ACTION_LEVELS = {"view_readonly", "desktop_only", "planned"}
INFRA_SCREENS = {"MainTabs", "AllFeatures"}  # 导航容器与「全部功能」枢纽，不需被页面行引用


def _read(path: Path) -> str:
    if not path.exists():
        raise SystemExit(f"check_page_parity: 缺少文件 {path.relative_to(REPO)}")
    return path.read_text(encoding="utf-8")


def web_routes() -> dict[str, str]:
    src = _read(WEB_APP)
    out: dict[str, str] = {}
    for path, comp in re.findall(r'<Route path="([^"]+)" element=\{<RequireAuth><(\w+)', src):
        out[path] = comp
    for path, comp in re.findall(r'<Route path="([^"]+)" element=\{<(\w+) />\}', src):
        out.setdefault(path, comp)
    out.pop("*", None)  # 兜底重定向不是页面
    return out


def mobile_nav() -> tuple[set[str], set[str]]:
    src = _read(MOBILE_APP)
    stack = set(re.findall(r'<RootStack\.Screen name="(\w+)"', src))
    tabs = set(re.findall(r'<Tab\.Screen name="(\w+)"', src))
    return stack, tabs


def _targets(path: Path) -> set[str]:
    return set(re.findall(r'target:\s*"(\w+)"', _read(path)))


def main() -> int:
    matrix = yaml.safe_load(_read(MATRIX)) or {}
    pages = matrix.get("pages") or []
    exemptions = matrix.get("exemptions") or {}
    routes = web_routes()
    stack, tabs = mobile_nav()
    registered = stack | tabs
    af_targets = _targets(ALL_FEATURES)
    wb_targets = _targets(WORKBENCH)

    problems: list[str] = []
    seen_routes: dict[str, int] = {}
    referenced: set[str] = set()

    if not pages:
        problems.append("矩阵为空：docs/build/page_parity.yaml 的 pages 段无条目")

    for row in pages:
        comp = row.get("web_component") or "?"
        route = row.get("web_route")
        parity = row.get("parity")
        discovery = row.get("discovery")
        screens = row.get("mobile_screens") or []
        label = f"{route or '(非路由)'} / {comp}"

        if parity not in PARITY:
            problems.append(f"{label}：parity={parity!r} 不在 {sorted(PARITY)}")
        if discovery not in DISCOVERY:
            problems.append(f"{label}：discovery={discovery!r} 不在 {sorted(DISCOVERY)}")

        # 1) 路由登记闭合（web→表）
        if route:
            seen_routes[route] = seen_routes.get(route, 0) + 1
            if route not in routes:
                problems.append(f"{label}：表中登记的路由在 apps/web/src/App.tsx 不存在（幽灵行）")

        # 2) 屏幕真实存在（表→端）
        if parity == "missing":
            if screens:
                problems.append(f"{label}：parity=missing 却登记了 mobile_screens={screens}")
            if not row.get("open_gap"):
                problems.append(f"{label}：parity=missing 必须显式 open_gap: true（缺口不能静默）")
        elif parity in ("full", "read_only"):
            if not screens:
                problems.append(f"{label}：parity={parity} 但没有 mobile_screens")
            for s in screens:
                if s not in registered:
                    problems.append(f"{label}：mobile_screens 里的 {s} 未在 apps/mobile/App.tsx 注册")

        referenced.update(screens)

        # 3) 可达性闭包
        if discovery == "tab":
            for s in screens:
                if s not in tabs:
                    problems.append(f"{label}：discovery=tab 但 {s} 不是 Tab.Screen")
        elif discovery == "workbench":
            for s in screens:
                if s not in wb_targets:
                    problems.append(f"{label}：discovery=workbench 但 {s} 不在 WorkbenchScreen 快捷入口")
        elif discovery == "all_features":
            for s in screens:
                if s not in af_targets:
                    problems.append(f"{label}：discovery=all_features 但 {s} 不在 AllFeaturesScreen")
        elif discovery in ("nested", "dialog"):
            entry = row.get("entry")
            if not entry:
                problems.append(f"{label}：discovery={discovery} 必须声明 entry（入口屏）")
            elif entry not in registered and entry not in INFRA_SCREENS:
                problems.append(f"{label}：entry={entry} 不是已注册的屏")
        elif discovery == "embedded" and not row.get("note"):
            problems.append(f"{label}：discovery=embedded 必须写 note 说明由谁承载")

        # 4) 豁免有据
        if parity in ("read_only", "desktop_only"):
            ref = row.get("exempt_ref")
            if ref not in exemptions:
                problems.append(f"{label}：parity={parity} 的 exempt_ref={ref!r} 不在 exemptions（须引 TECH §9〔R6〕）")

        # 5) 动作缺口必须逐条定级（阶段 4.1）
        action_gaps = row.get("actions_gap") or []
        action_levels = row.get("actions_level") or {}
        if action_gaps and not isinstance(action_levels, dict):
            problems.append(f"{label}：actions_level 必须是 {{api: level}} 映射")
        elif isinstance(action_levels, dict):
            for api in action_gaps:
                level = action_levels.get(api)
                if level not in ACTION_LEVELS:
                    problems.append(
                        f"{label}：动作缺口 {api} 未定级（actions_level 须为 {sorted(ACTION_LEVELS)} 之一）"
                    )
                elif level == "desktop_only" and row.get("exempt_ref") not in exemptions:
                    problems.append(
                        f"{label}：动作 {api} 定级 desktop_only 但未引 exemptions（须有 exempt_ref）"
                    )
            for api in action_levels:
                if api not in action_gaps:
                    problems.append(f"{label}：actions_level 里的 {api} 不在 actions_gap（定级无对应缺口）")

    # 1b) 路由登记闭合（表→web 反查：App.tsx 里的路由必须都在表里）
    for route in routes:
        if route not in seen_routes:
            problems.append(f"apps/web/src/App.tsx 的路由 {route} 未在矩阵登记")
    for route, n in seen_routes.items():
        if n > 1:
            problems.append(f"路由 {route} 在矩阵中重复登记 {n} 次")

    # 5) 无孤儿屏
    for s in sorted(registered - referenced - INFRA_SCREENS):
        problems.append(f"mobile 屏 {s} 已注册但矩阵未引用（孤儿屏：入口存在却无对应页面登记）")

    missing = [r for r in pages if r.get("parity") == "missing"]
    gaps = [(r.get("web_route") or r.get("web_component"), a, (r.get("actions_level") or {}).get(a))
            for r in pages for a in (r.get("actions_gap") or [])]
    by_level: dict[str, list[tuple[str, str]]] = {lv: [] for lv in sorted(ACTION_LEVELS)}
    for comp, api, level in gaps:
        by_level.setdefault(str(level), []).append((comp, api))

    print(f"矩阵：{len(pages)} 行 / web 路由 {len(routes)} 条 / mobile 栈屏 {len(stack)} + Tab {len(tabs)}")
    print(f"已登记缺口：{len(missing)} 屏（{[m.get('web_component') for m in missing]}）"
          f" · 动作缺口 {len(gaps)} 组（已逐条定级）")
    labels = {
        "view_readonly": "只读查看（本端已覆盖）",
        "desktop_only": "桌面专属（〔R6〕维护类豁免）",
        "planned": "排期（后续波次，缺口保留可见）",
    }
    for level in ("view_readonly", "desktop_only", "planned"):
        items = by_level.get(level) or []
        if not items:
            continue
        print(f"  [{labels[level]}] {len(items)} 组")
        for comp, api in items:
            print(f"    - {comp}: {api}")

    if problems:
        print("\ncheck_page_parity: FAIL")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("\ncheck_page_parity: PASS（路由闭合、屏存在、可达性闭包、豁免有据、无孤儿屏）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
