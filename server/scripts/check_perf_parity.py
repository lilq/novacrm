"""双侧判定口径一致性机检（PERF_DESIGN §8.3〔P14〕；GATE-P 静态段，进 make gate）。

防「同名指标、两种口径」：Python 判定/口径层与 k6 JS 镜像必须逐键一致（fail-closed）——
- tests/perf/judge.py 的 JUDGE_FIELDS / GOODPUT_FORMULA / fault_window 键
  ↔ tools/perf/lib/judge.js 的 LEVEL_KEYS / GOODPUT_FORMULA / faultBoundary 键；
- infra/stream_metrics.py 的 tokenize CJK 区段 / MAX_INTERVAL_SAMPLES
  ↔ tools/perf/lib/segments.js 的 CJK 区段 / MAX_INTERVAL_SAMPLES。

实现为纯文件解析（不 import JS 运行时）：JS 侧抓取结构化导出声明，Python 侧用 AST——
任何一侧漏声明、漏键、改了公式而不改镜像，本脚本退出码 1（红 = 阻断合并）。
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
PY_JUDGE = REPO / "server" / "tests" / "perf" / "judge.py"
JS_JUDGE = REPO / "tools" / "perf" / "lib" / "judge.js"
PY_STREAM = REPO / "server" / "infra" / "stream_metrics.py"
JS_STREAM = REPO / "tools" / "perf" / "lib" / "segments.js"


def py_judge_facts() -> dict:
    tree = ast.parse(PY_JUDGE.read_text())
    fields = formula = None
    fault_keys: set[str] = set()
    for node in ast.walk(tree):
        # JUDGE_FIELDS: tuple[str,...] = (...) 是 AnnAssign（带注解），GOODPUT_FORMULA 是 Assign
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        for t in targets:
            if isinstance(t, ast.Name) and t.id == "JUDGE_FIELDS" and isinstance(node.value, ast.Tuple):
                fields = [ast.literal_eval(e) for e in node.value.elts]
            if isinstance(t, ast.Name) and t.id == "GOODPUT_FORMULA" and isinstance(node.value, ast.Constant):
                formula = node.value.value
    src = PY_JUDGE.read_text()
    for key in ("declared_degraded", "verified_facts_hit"):
        if key in src:
            fault_keys.add(key)
    return {"fields": fields, "formula": formula, "fault_keys": fault_keys}


def js_judge_facts() -> dict:
    src = JS_JUDGE.read_text()
    m = re.search(r"export const LEVEL_KEYS\s*=\s*\[([^\]]*)\]", src, re.S)
    keys = re.findall(r'"([a-z0-9_]+)"', m.group(1)) if m else None
    m2 = re.search(r'GOODPUT_FORMULA\s*=\s*"([^"]+)"', src)
    formula = m2.group(1) if m2 else None
    fault_keys = {k for k in ("declared_degraded", "verified_facts_hit") if k in src}
    return {"fields": keys, "formula": formula, "fault_keys": fault_keys}


def cjk_ranges(src: str) -> set[str]:
    # 兼容单/双反斜杠写法（py 原始串 \u3400；js 字符串 \\u3400→RegExp 收到 \u3400——语义同一段）
    return set(re.findall(r"\\{1,2}u([0-9a-fA-F]{4})-\\{1,2}u([0-9a-fA-F]{4})", src))


def stream_facts() -> tuple[dict, dict]:
    py_src = PY_STREAM.read_text()
    js_src = JS_STREAM.read_text()
    py = {
        "cjk": cjk_ranges(py_src),
        "max_samples": None,
        "boundary_source": None,
    }
    m = re.search(r"MAX_INTERVAL_SAMPLES\s*=\s*(\d+)", py_src)
    py["max_samples"] = int(m.group(1)) if m else None
    m = re.search(r'TOKEN_BOUNDARY_SOURCE\s*=\s*"([^"]+)"', py_src)
    py["boundary_source"] = m.group(1) if m else None
    js = {
        "cjk": cjk_ranges(js_src),
        "max_samples": None,
        "boundary_source": None,
    }
    m = re.search(r"export const MAX_INTERVAL_SAMPLES\s*=\s*(\d+)", js_src)
    js["max_samples"] = int(m.group(1)) if m else None
    m = re.search(r'export const TOKEN_BOUNDARY_SOURCE\s*=\s*"([^"]+)"', js_src)
    js["boundary_source"] = m.group(1) if m else None
    return py, js


def main() -> int:
    problems: list[str] = []
    pj, jj = py_judge_facts(), js_judge_facts()

    if pj["fields"] is None:
        problems.append("judge.py 未找到 JUDGE_FIELDS 声明（口径必须显式可机检）")
    if jj["fields"] is None:
        problems.append("judge.js 未找到 LEVEL_KEYS 导出（k6 侧镜像必须显式可机检）")
    if pj["fields"] and jj["fields"]:
        missing_in_js = sorted(set(pj["fields"]) - set(jj["fields"]))
        extra_in_js = sorted(set(jj["fields"]) - set(pj["fields"]))
        if missing_in_js:
            problems.append(f"judge.js 缺字段：{missing_in_js}")
        if extra_in_js:
            problems.append(f"judge.js 多字段：{extra_in_js}")
    if pj["formula"] != jj["formula"]:
        problems.append(f"GOODPUT_FORMULA 不一致：py={pj['formula']!r} js={jj['formula']!r}")
    if pj["fault_keys"] != jj["fault_keys"]:
        problems.append(f"fault_window 键集不一致：py={sorted(pj['fault_keys'])} js={sorted(jj['fault_keys'])}")

    ps, js_ = stream_facts()
    if ps["cjk"] != js_["cjk"]:
        problems.append(f"tokenize CJK 区段不一致：py={sorted(ps['cjk'])} js={sorted(js_['cjk'])}")
    if ps["max_samples"] != js_["max_samples"] or ps["max_samples"] is None:
        problems.append(f"MAX_INTERVAL_SAMPLES 不一致：py={ps['max_samples']} js={js_['max_samples']}")
    if ps["boundary_source"] is None:
        problems.append("stream_metrics.py 缺 TOKEN_BOUNDARY_SOURCE 声明（口径单一事实源必须自标识）")
    elif js_["boundary_source"] is None or ps["boundary_source"] not in js_["boundary_source"]:
        problems.append(
            f"segments.js 的 TOKEN_BOUNDARY_SOURCE 未声明镜像 PY 事实源：py={ps['boundary_source']!r} js={js_['boundary_source']!r}")

    if problems:
        print("check_perf_parity: FAIL（Python 与 k6 判定口径漂移——改一侧必改另一侧，PERF_DESIGN §8.3）")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("check_perf_parity: PASS（judge 字段/公式/故障窗键 + tokenize 区段/采样上限/事实源声明 逐项一致）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
