"""数据档完整性清单（PERF_DESIGN §6.1.4）：source-manifest.json 的构建与校验。

manifest 是 verify-run.py「防混轮」指纹的事实源（§8.1 perf-dataset 判定项）：
- build：扫 datasets/*/*.jsonl 逐文件 SHA-256 + 生成参数（无时间戳——保字节稳定）；
- verify：校验 manifest 结构 + 每个已登记文件的 sha 一致 + 无未登记档混入。

用法（容器内或宿主机 venv）：
  python scripts/perf_manifest.py build
  python scripts/perf_manifest.py verify --tier reference
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PERF_ROOT = REPO / "deploy" / "perf"
DATASETS_DIR = PERF_ROOT / "datasets"
MANIFEST_PATH = PERF_ROOT / "source-manifest.json"
SCHEMA_VERSION = "nova-perf-dataset/v1"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build() -> int:
    """扫描 datasets/ 全档重建 manifest（幂等：同文件同 sha）。"""
    manifest: dict = {"schema": SCHEMA_VERSION, "seed": 42, "tiers": {}}
    for tier_dir in sorted(DATASETS_DIR.iterdir()) if DATASETS_DIR.exists() else []:
        if not tier_dir.is_dir():
            continue
        files: dict[str, str] = {}
        for f in sorted(tier_dir.glob("*.jsonl")):
            files[f.name] = _sha(f)
        if files:
            manifest["tiers"][tier_dir.name] = {"files": files, "schema": SCHEMA_VERSION}
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2))
    print(f"perf_manifest: build 完成（tiers={sorted(manifest['tiers'])}）→ {MANIFEST_PATH.relative_to(REPO)}")
    return 0


def verify(tier: str | None) -> int:
    """校验 manifest 与 datasets 的一致性（防混轮 + 防篡改）。"""
    problems: list[str] = []
    if not MANIFEST_PATH.exists():
        print("perf_manifest: verify FAIL —— source-manifest.json 不存在（先 build 或跑 seed_perf）")
        return 1
    manifest = json.loads(MANIFEST_PATH.read_text())
    tiers = manifest.get("tiers", {})
    check_tiers = [tier] if tier else sorted(tiers)
    for t in check_tiers:
        if t not in tiers:
            problems.append(f"档 {t} 未登记")
            continue
        tier_dir = DATASETS_DIR / t
        for name, sha in tiers[t].get("files", {}).items():
            p = tier_dir / name
            if not p.exists():
                problems.append(f"档 {t}/{name} 文件缺失")
            elif _sha(p) != sha:
                problems.append(f"档 {t}/{name} sha 不符（防混轮红线）")
        for p in tier_dir.glob("*.jsonl"):
            if p.name not in tiers[t].get("files", {}):
                problems.append(f"档 {t}/{p.name} 未登记（未入 manifest 的散档混入）")
    if problems:
        print("perf_manifest: verify FAIL")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"perf_manifest: verify PASS（tiers={check_tiers}）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="性能数据档 manifest（SHA-256 完整性清单）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    v = sub.add_parser("verify")
    v.add_argument("--tier", default=None)
    args = ap.parse_args()
    return build() if args.cmd == "build" else verify(args.tier)


if __name__ == "__main__":
    sys.exit(main())
