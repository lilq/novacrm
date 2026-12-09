"""静默 except 棘轮（W0.4）：S110/BLE001 只降不升。

背景：仓库历史约 30+ 处 `try/except: pass` 与大量裸 `except Exception`。一次性清零风险高、
收益低；采用**棘轮**：以基线文件锁定当前允许数量，任何新增即 fail-closed（红），已修复的
数量可逐步下调基线直到清零。

运行：`python scripts/check_lint_ratchet.py`（依赖 ruff；由 make static-checks 调用）。
基线：`server/lint_ratchet_baseline.json`（{"S110": 32, "BLE001": 201}）。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
BASELINE = SERVER / "lint_ratchet_baseline.json"
RULES = ("S110", "BLE001")


def _ruff_counts() -> dict[str, int] | None:
    try:
        out = subprocess.run(
            [sys.executable, "-m", "ruff", "check", "server",
             "--config", "server/ruff.toml", "--select", "S110,BLE001",
             "--output-format", "concise"],
            cwd=SERVER.parent, capture_output=True, text=True, timeout=300,
        )
    except FileNotFoundError:
        return None
    # ruff 退出码 1 = 有告警；命令本身成功仍可解析 stdout
    counts = {r: 0 for r in RULES}
    for line in out.stdout.splitlines():
        for r in RULES:
            if re.search(rf"\b{r}\b", line):
                counts[r] += 1
                break
    return counts


def main() -> int:
    counts = _ruff_counts()
    if counts is None:
        print("check_lint_ratchet: SKIP（ruff 未安装；`pip install -r requirements-dev.txt`）")
        return 0
    baseline = json.loads(BASELINE.read_text()) if BASELINE.exists() else {r: 10**9 for r in RULES}
    regressed: list[str] = []
    for r in RULES:
        cur, base = counts[r], int(baseline.get(r, 10**9))
        flag = "OK" if cur <= base else "REGRESS"
        print(f"  {r}: {cur}（基线 {base}）{flag}")
        if cur > base:
            regressed.append(f"{r} {base}→{cur}")
    if regressed:
        print(f"\ncheck_lint_ratchet: FAIL —— 新增静默 except 债务：{', '.join(regressed)}"
              f"（修复或下调前不允许合入；如为有意吞异常请加 `# noqa`）")
        return 1
    print("\ncheck_lint_ratchet: PASS（S110/BLE001 未超过基线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
