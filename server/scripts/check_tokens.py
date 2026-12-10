"""设计 token 一致性机检（阶段 4.3）。

唯一事实源：`packages/shared/tokens.json`。
两份载体必须与它逐值一致，否则「web 改了色、app 没跟」会在真机上才被发现：
- `apps/web/src/index.css` 的 `@theme` 块（CSS 变量，Tailwind v4 生成 `bg-*` 工具类）；
- `apps/mobile/src/theme/tokens.ts`（RN 没有 CSS 变量，只能用常量）。

用法：python scripts/check_tokens.py（纯静态，接入 make static-checks）
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
TOKENS = REPO / "packages" / "shared" / "tokens.json"
WEB_CSS = REPO / "apps" / "web" / "src" / "index.css"
MOBILE_TS = REPO / "apps" / "mobile" / "src" / "theme" / "tokens.ts"
MOBILE_SRC = REPO / "apps" / "mobile" / "src"
MOBILE_APP = REPO / "apps" / "mobile" / "App.tsx"

# tokens.json 键 → CSS 变量名
CSS_NAME = {
    "background": "--color-background",
    "foreground": "--color-foreground",
    "card": "--color-card",
    "cardForeground": "--color-card-foreground",
    "popover": "--color-popover",
    "popoverForeground": "--color-popover-foreground",
    "primary": "--color-primary",
    "primaryForeground": "--color-primary-foreground",
    "secondary": "--color-secondary",
    "secondaryForeground": "--color-secondary-foreground",
    "muted": "--color-muted",
    "mutedForeground": "--color-muted-foreground",
    "accent": "--color-accent",
    "accentForeground": "--color-accent-foreground",
    "destructive": "--color-destructive",
    "destructiveForeground": "--color-destructive-foreground",
    "border": "--color-border",
    "input": "--color-input",
    "ring": "--color-ring",
    "sidebar": "--color-sidebar",
    "sidebarForeground": "--color-sidebar-foreground",
    "sidebarAccent": "--color-sidebar-accent",
    "sidebarPrimary": "--color-sidebar-primary",
    "sidebarBorder": "--color-sidebar-border",
    "sidebarMuted": "--color-sidebar-muted",
}


def main() -> int:
    tokens = json.loads(TOKENS.read_text(encoding="utf-8"))
    colors: dict[str, str] = tokens.get("colors") or {}
    radius: dict[str, int] = tokens.get("radius") or {}
    css = WEB_CSS.read_text(encoding="utf-8")
    ts = MOBILE_TS.read_text(encoding="utf-8")

    problems: list[str] = []
    for key, value in colors.items():
        css_name = CSS_NAME.get(key)
        if not css_name:
            problems.append(f"tokens.json 的 {key} 未在脚本 CSS_NAME 里登记（新增 token 要同时登记）")
            continue
        if not re.search(rf"{re.escape(css_name)}\s*:\s*{re.escape(value)}", css):
            problems.append(f"web index.css 缺 {css_name}: {value}（与 tokens.json 不一致）")
        if not re.search(rf"\b{re.escape(key)}\s*:\s*\"{re.escape(value)}\"", ts):
            problems.append(f"mobile theme/tokens.ts 缺 {key}: \"{value}\"（与 tokens.json 不一致）")

    # mobileOnly：只在 RN 存在（web 无对应 CSS 变量），因此只校验 tokens.ts
    mobile_only: dict[str, str] = tokens.get("mobileOnly") or {}
    for key, value in mobile_only.items():
        if not re.search(rf"\b{re.escape(key)}\s*:\s*\"{re.escape(value)}\"", ts):
            problems.append(f"mobile theme/tokens.ts 缺 mobileOnly.{key}: \"{value}\"")
    # tagColors：业务标签色的集中登记处（页面写裸 hex 时必须先登记在这里）
    tag_colors: dict[str, str] = tokens.get("tagColors") or {}
    for key, value in tag_colors.items():
        if not re.search(rf"\b{re.escape(key)}\s*:\s*\"{re.escape(value)}\"", ts):
            problems.append(f"mobile theme/tokens.ts 缺 tagColors.{key}: \"{value}\"")
    allowed = {v.lower() for v in list(colors.values()) + list(mobile_only.values()) + list(tag_colors.values())}
    scanned = 0
    hex_re = re.compile(r'"#[0-9a-fA-F]{3,8}"')
    files = sorted(MOBILE_SRC.rglob("*.tsx")) + [MOBILE_APP]
    for f in files:
        if f.name == "tokens.ts":
            continue
        scanned += 1
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            for m in hex_re.finditer(line):
                if m.group(0).strip('"').lower() in allowed:
                    continue
                problems.append(f"{f.relative_to(REPO)}:{i} 未登记色值 {m.group(0)}（先写进 tokens.json 再引用）")

    for key, px in radius.items():
        if f"--radius-{key}: {px}px" not in css and f"--radius-{key}: {px / 16}rem" not in css:
            problems.append(f"web index.css 缺圆角 --radius-{key}（tokens.json = {px}px）")
        if not re.search(rf"\b{key}\s*:\s*{px}\b", ts):
            problems.append(f"mobile theme/tokens.ts 缺圆角 {key}（tokens.json = {px}）")

    if problems:
        print(f"check_tokens: FAIL（{len(problems)} 处）")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"check_tokens: PASS（{len(colors)} 共享色 + {len(mobile_only)} RN 补充色 + "
          f"{len(tag_colors)} 标签色 + {len(radius)} 圆角；扫描 {scanned} 个 RN 文件无未登记色值）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
