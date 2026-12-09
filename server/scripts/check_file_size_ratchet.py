"""文件大小棘轮（W3.4）：阻止业务代码继续膨胀。

规则（棘轮）：
- 已入基线的大文件（>阈值）：**允许不变或变小**，禁止继续变大；
- 未入基线的新文件：不得超过阈值（新增大文件即红）。

用法：
  python scripts/check_file_size_ratchet.py --write-baseline   # 生成/更新基线（人工确认后提交）
  python scripts/check_file_size_ratchet.py                    # 校验（CI/gate）
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
DIRS = ["ai", "api", "infra", "modules", "rules", "worker", "scheduler"]
BASELINE = SERVER / "scripts" / "file_size_baseline.json"
THRESHOLD = 500


def _scan() -> dict[str, int]:
    out: dict[str, int] = {}
    for d in DIRS:
        root = SERVER / d
        if not root.exists():
            continue
        for p in root.rglob("*.py"):
            if "__pycache__" in p.parts:
                continue
            rel = str(p.relative_to(SERVER))
            out[rel] = len(p.read_text(encoding="utf-8").splitlines())
    return out


def main() -> int:
    cur = _scan()
    write = "--write-baseline" in sys.argv

    if write:
        base = {p: c for p, c in cur.items() if c > THRESHOLD}
        BASELINE.write_text(json.dumps(base, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8")
        print(f"check_file_size_ratchet: baseline 写入 {len(base)} 个 >{THRESHOLD} 行文件")
        return 0

    baseline: dict[str, int] = {}
    if BASELINE.exists():
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))

    problems: list[str] = []
    for p, c in sorted(cur.items()):
        if c <= THRESHOLD:
            continue
        if p not in baseline:
            problems.append(f"{p}: {c} > {THRESHOLD}（新增大文件，未入基线）")
        elif c > baseline[p]:
            problems.append(f"{p}: {c} > 基线 {baseline[p]}（棘轮：只允许不增或变小）")

    if problems:
        print("check_file_size_ratchet: FAIL")
        for x in problems:
            print("  -", x)
        return 1
    print(f"check_file_size_ratchet: PASS（>{THRESHOLD} 行文件均在基线内且未增长）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
