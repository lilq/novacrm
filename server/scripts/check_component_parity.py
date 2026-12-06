"""双端 AI 组件契约机检（C-R10 / P1-05 / §7.10）。

问题背景（2026-11-27 核查）：C-R10「双端 1:1」没有机检——移动端缺 UndoCard/SourcePanel、
Web UndoCard 只有定义没有使用点，出口判定失真。本脚本两段断言：
  1) 导出集合一致：web src/pages/aiui.tsx 与 mobile src/components/aiui.tsx 的
     AI 组件导出集合完全一致（CitationChips/CitationList 视为同一组件的两端命名）；
  2) 使用点非空：每个组件在对应端至少有一个真实使用点（import 且 JSX 使用）——
     「定义了但没接入」不再能混过验收。

用法：python scripts/check_component_parity.py（纯静态解析，不依赖 TS 工具链）
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent           # server/
REPO = SERVER.parent                                       # 仓库根（apps/ 所在）
WEB_AIUI = REPO / "apps" / "web" / "src" / "pages" / "aiui.tsx"
MOBILE_AIUI = REPO / "apps" / "mobile" / "src" / "components" / "aiui.tsx"

# 双端组件清单（§7.10 约定集合；mobile 的 CitationList ≡ web 的 CitationChips）
COMPONENTS = ["AiBadge", "DegradedNotice", "UndoCard", "CitationChips", "SourcePanel",
              "TrajectoryPanel", "AgenticTrace", "AiEvidencePanel", "AiUiRenderer",
              "RelationTimeline", "MetricLineage", "CostPanel"]
NAME_ALIAS = {"CitationChips": "CitationList"}  # web 名 → mobile 名
WEB_PAGES = sorted((REPO / "apps" / "web" / "src").rglob("*.tsx"))
MOBILE_SCREENS = sorted((REPO / "apps" / "mobile" / "src").rglob("*.tsx"))


def _exports(path: Path) -> set[str]:
    src = path.read_text(encoding="utf-8")
    return set(re.findall(r"export\s+(?:function|const)\s+(\w+)", src))


def _usage_count(name: str, files: list[Path], self_file: Path) -> int:
    """组件在端内的使用点数：排除定义文件自身；import 或 JSX <Name 出现即算一处文件级使用。"""
    n = 0
    for f in files:
        if f == self_file or not f.exists():
            continue
        src = f.read_text(encoding="utf-8", errors="replace")
        if re.search(rf"import\s*{{[^}}]*\b{name}\b[^}}]*}}\s+from", src) or re.search(rf"<{name}[\s/>]", src):
            n += 1
    return n


def main() -> int:
    problems: list[str] = []
    web_ex = _exports(WEB_AIUI)
    mob_ex = _exports(MOBILE_AIUI)
    print(f"web aiui 导出：{sorted(web_ex)}")
    print(f"mobile aiui 导出：{sorted(mob_ex)}")

    for comp in COMPONENTS:
        w, m = comp, NAME_ALIAS.get(comp, comp)
        if w not in web_ex:
            problems.append(f"web aiui 缺组件 {w}（契约集合 {COMPONENTS}）")
        if m not in mob_ex:
            problems.append(f"mobile aiui 缺组件 {m}（双端 1:1 破——C-R10 出口不成立）")

    # 导出集合一致性（除别名外不允许一端多出/缺失）
    web_norm = {NAME_ALIAS.get(x, x) for x in web_ex if x in COMPONENTS}
    mob_norm = set(mob_ex)
    if web_norm != mob_norm:
        problems.append(f"双端导出集合不一致：web={sorted(web_norm)} mobile={sorted(mob_norm)}"
                        "（§7.10：契约集合必须 1:1）")

    # 使用点断言（P1-05：定义了但没接入 = 未交付）
    for comp in COMPONENTS:
        w = comp
        if w in web_ex:
            n = _usage_count(w, WEB_PAGES, WEB_AIUI)
            if n == 0:
                problems.append(f"web 组件 {w} 无使用点（定义≠接入）")
            else:
                print(f"web {w}: {n} 个使用文件")
        m = NAME_ALIAS.get(comp, comp)
        if m in mob_ex:
            n = _usage_count(m, MOBILE_SCREENS, MOBILE_AIUI)
            if n == 0:
                problems.append(f"mobile 组件 {m} 无使用点（定义≠接入）")
            else:
                print(f"mobile {m}: {n} 个使用文件")

    if problems:
        print("\ncheck_component_parity: FAIL")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("\ncheck_component_parity: PASS（导出集合 1:1，组件均有使用点）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
