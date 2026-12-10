"""前端原子与色值机检（阶段 2 验收：不再手写原子标签、色值走语义 token）。

两条断言（扫 `apps/web/src/pages/**` 与 `apps/web/src/components/*.tsx`，`components/ui/` 自身除外）：

  1) 禁用裸原子标签：`<button>/<input>/<select>/<textarea>/<table>/<thead>/<tbody>/<tr>/<th>/<td>`
     必须走 `components/ui/*` 的组件（或 `i7ui` 的常量 + 既有封装）。理由：裸标签无法统一
     焦点环、禁用态与内边距，迁移后又会各处漂移。
  2) 禁用中性/品牌色阶：`bg-white`、`gray/slate/zinc/neutral/stone`（除 gray-400 最弱提示）、
     `blue-600`（品牌色）一律改语义 token。
     **允许的是承载含义的状态色**：green/amber/red 全档、blue 除 600 外的档位、indigo（AI 身份色）——
     它们表达成功/警告/危险/信息/AI，换成主题 token 反而丢语义。

用法：python scripts/check_ui_atoms.py（纯静态，不依赖 node；接入 make static-checks）
红 = 阻断合并。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
WEB_SRC = REPO / "apps" / "web" / "src"
PAGES = WEB_SRC / "pages"
COMPONENTS = WEB_SRC / "components"
MOBILE_SRC = REPO / "apps" / "mobile" / "src"

BARE_TAGS = ["button", "input", "select", "textarea", "table", "thead", "tbody", "tr", "th", "td"]
BARE_RE = re.compile(r"<(" + "|".join(BARE_TAGS) + r")(?=[\s/>])")

# 违规判定：中性色阶（除 gray-400）+ 品牌蓝 blue-600；状态色（green/amber/red/indigo/其余 blue）放行
NEUTRAL_HUES = {"gray", "slate", "zinc", "neutral", "stone"}
PALETTE_RE = re.compile(
    r"\b(?:bg|text|border|divide|ring)-(gray|slate|zinc|neutral|stone|blue)-(\d{2,3})(?:/\d+)?"
)


def _files() -> list[Path]:
    out = sorted(PAGES.rglob("*.tsx"))
    out += [p for p in sorted(COMPONENTS.glob("*.tsx"))]
    return out


# 阶段 4.6：RN 侧禁止再写局部空态/提示样式——统一 `components/ui` 的 EmptyState/Notice
RN_HINT_RE = re.compile(r"style=\{(?:styles|S|St)\.(?:empty|hint|emptyRows)\}")


def _mobile_problems() -> list[tuple[str, int, str]]:
    out: list[tuple[str, int, str]] = []
    for p in sorted(MOBILE_SRC.rglob("*.tsx")):
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if RN_HINT_RE.search(line):
                out.append((str(p.relative_to(REPO)), i, "局部空态样式（改用 components/ui 的 EmptyState）"))
    return out


def main() -> int:
    problems: list[tuple[str, int, str]] = []
    for p in _files():
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith(("*", "//")):
                continue  # 注释里的示例不算
            for m in BARE_RE.finditer(line):
                problems.append((str(p.relative_to(REPO)), i, f"裸原子标签 <{m.group(1)}>（改用 components/ui 组件）"))
            for m in PALETTE_RE.finditer(line):
                hue, shade = m.group(1), m.group(2)
                neutral_violation = hue in NEUTRAL_HUES and not (hue == "gray" and shade == "400")
                brand_violation = hue == "blue" and shade == "600"
                if not (neutral_violation or brand_violation):
                    continue
                problems.append((str(p.relative_to(REPO)), i, f"中性/品牌色阶 {m.group(0)}（改用语义 token；状态色不受影响）"))

    problems.extend(_mobile_problems())

    if problems:
        print(f"check_ui_atoms: FAIL（{len(problems)} 处）")
        for f, i, msg in problems[:40]:
            print(f"  - {f}:{i} {msg}")
        if len(problems) > 40:
            print(f"  ... 其余 {len(problems) - 40} 处略")
        return 1
    print(f"check_ui_atoms: PASS（{len(_files())} 个 web 文件无裸标签/色阶；RN 侧无局部空态样式）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
