#!/usr/bin/env python3
"""目录新鲜度校验（HM7）：重新生成并与库内版本 diff，不一致即 exit 1（make gate fail-closed）。

用法：python scripts/verify_catalog.py
挂载点：Makefile static-checks（check_manifest 之后）。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gen_catalog import OUT, generate_all  # noqa: E402


def main() -> int:
    files = generate_all()
    problems: list[str] = []
    for name, content in files.items():
        path = OUT / name
        if not path.exists():
            problems.append(f"docs/generated/{name} 缺失（先运行 python scripts/gen_catalog.py）")
            continue
        current = path.read_text(encoding="utf-8")
        if current != content:
            problems.append(f"docs/generated/{name} 与代码不一致（文档腐烂——请重新生成并入库）")
    if problems:
        print("verify_catalog: FAIL")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"verify_catalog: PASS（{len(files)} 个生成式目录与代码一致）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
