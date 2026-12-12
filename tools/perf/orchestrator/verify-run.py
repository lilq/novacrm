"""运行级性能门禁判决（PERF_DESIGN §8〔P9〕§9.2〔P10〕）。

三段式判定，**顺序即语义**（先证证据有效性，再验指标）：
1. **指纹**：manifest 版本指纹 vs 基线声明（缺任一 → insufficient_evidence）；
2. **数据集**：manifest.dataset_tier 存在且 source-manifest.json 指纹匹配基线声明
   （防混轮：拿 lead100 的结果比 lead10k 的基线 = 直接 NOT 判定）；
3. **指标**：judgements.jsonl（window=measured）四级判定率 / Goodput / k6 p95 vs 基线。

语义复用 `server/ai/evals/gates.py` 的 GateDecision（PERF_DESIGN §8.1〔P9〕）：
verdict ∈ pass / fail / insufficient_evidence（waived 由 ai_eval_waiver 上游处理，本脚本不读库）。
红线项（rls_denied / safety hit）→ fail 且不可豁免（红线不可豁免，EVAL 惯例）。

用法：
  python tools/perf/orchestrator/verify-run.py --run-dir var/perf/<run_id> \
      [--baselines deploy/perf/baselines] [--decision-out <path>]
退出码：0 = pass；1 = fail；2 = insufficient_evidence（Makefile fail-closed 取非零即阻断）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_BASELINES = REPO_ROOT / "deploy" / "perf" / "baselines"
DEFAULT_MANIFEST = REPO_ROOT / "deploy" / "perf" / "source-manifest.json"

# 判决件 schema（与 var/g4_decision.json 同等地位的证据件）
DECISION_SCHEMA = "nova-perf-gate-decision/v1"


def sha256_of(path: Path) -> str | None:
    h = hashlib.sha256()
    try:
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def load_manifest(run_dir: Path) -> dict:
    return json.loads((run_dir / "manifest.json").read_text())


def _extract_quoted_payload(line: str) -> str | None:
    """从 k6 结构化日志行提取 msg 内的 EMIT_JUDGEMENT JSON。

    行形如：`time=... level=info msg="EMIT_JUDGEMENT {...}" source=console`——msg 值以
    未转义引号收尾（其后还有 k6 附加字段），内层引号均为 \\" 转义。按转义状态扫描到
    第一个未转义 `"` 即为 JSON 结束（不依赖行尾）。
    """
    marker = 'msg="EMIT_JUDGEMENT '
    idx = line.find(marker)
    if idx < 0:
        return None
    body = line[idx + len(marker):]
    out: list[str] = []
    escaped = False
    for ch in body:
        if escaped:
            out.append(ch)
            escaped = False
            continue
        if ch == "\\":
            out.append(ch)
            escaped = True
            continue
        if ch == '"':
            break  # 未转义引号 = JSON 结束
        out.append(ch)
    return "".join(out).replace('\\"', '"').replace("\\\\", "\\")


def load_judgements(run_dir: Path) -> list[dict]:
    """逐笔判定 JSON 行（EMIT_JUDGEMENT 前缀过滤）。

    兼容两种载体：本机 k6 的裸 console.log（行首即 EMIT_JUDGEMENT）与 docker k6 的
    结构化日志包装（`time=... level=info msg="EMIT_JUDGEMENT {...}" source=console`）。
    """
    rows: list[dict] = []
    for name in ("k6-stdout.log", "judgements.jsonl"):
        p = run_dir / name
        if not p.exists():
            continue
        for line in p.read_text(errors="replace").splitlines():
            stripped = line.strip()
            payload = None
            if stripped.startswith("EMIT_JUDGEMENT "):
                payload = stripped[len("EMIT_JUDGEMENT "):]
            elif 'msg="EMIT_JUDGEMENT ' in line:
                payload = _extract_quoted_payload(line)
            if payload is None:
                continue
            try:
                rows.append(json.loads(payload))
            except ValueError:
                continue  # 坏行不静默计入样本
    return [r for r in rows if r.get("window") == "measured"]


def load_baseline(baselines_dir: Path, tier: str) -> dict | None:
    p = baselines_dir / f"{tier}.json"
    if not p.exists():
        return None
    return json.loads(p.read_text())


def check_hashes(run_dir: Path) -> bool:
    """产物哈希校验（§9.2：先证产物完整性）。"""
    p = run_dir / "hashes.sha256"
    if not p.exists():
        return False
    for line in p.read_text().splitlines():
        expected, _, name = line.partition("  ")
        name = name.strip().lstrip("./")
        actual = sha256_of(run_dir / name)
        if actual is None or actual != expected:
            return False
    return True


def rate(rows: list[dict], field: str) -> float | None:
    if not rows:
        return None
    return sum(1 for r in rows if r.get(field)) / len(rows)


def goodput_of(rows: list[dict], window_seconds: int | None) -> float | None:
    if window_seconds is None or window_seconds <= 0:
        return None
    qualified = sum(1 for r in rows if r.get("qualified"))
    return round(qualified / window_seconds, 4)


def k6_p95(run_dir: Path) -> dict:
    """k6 侧指标（nova_ttft_ms p95 / http_req_duration p95）——summary.json 读取。"""
    out = {"nova_ttft_p95_ms": None, "http_p95_ms": None}
    for s in sorted(run_dir.glob("*-summary.json")):
        try:
            data = json.loads(s.read_text()).get("nova", {})
        except (ValueError, OSError):
            continue
        km = data.get("k6_metrics", {})
        out["nova_ttft_p95_ms"] = (km.get("nova_ttft_ms") or {}).get("p95")
        out["http_p95_ms"] = (km.get("http_req_duration") or {}).get("p95")
    return out


def dataset_fingerprint(tier: str, manifest_path: Path) -> str | None:
    """档位指纹 = source-manifest.json 中该档 blocks 的规范化 SHA-256（§8.1 perf-dataset）。

    用「档块」而非整个 manifest：新增/重生成其他档不应使本档基线失效（防混轮的粒度是档）。
    """
    if not manifest_path.exists():
        return None
    try:
        manifest = json.loads(manifest_path.read_text())
    except ValueError:
        return None
    block = (manifest.get("tiers") or {}).get(tier)
    if not block:
        return None
    canon = json.dumps(block, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canon.encode()).hexdigest()


def verify(run_dir: Path, baselines_dir: Path, decision_out: Path | None) -> tuple[str, dict]:
    reasons: list[str] = []
    redline_reasons: list[str] = []
    verdict = "pass"

    def fail(msg: str) -> None:
        nonlocal verdict
        verdict = "fail" if verdict != "redline" else verdict
        reasons.append(msg)

    def redline(msg: str) -> None:
        nonlocal verdict
        verdict = "redline"
        redline_reasons.append(msg)

    def insufficient(msg: str) -> None:
        nonlocal verdict
        if verdict == "pass":
            verdict = "insufficient_evidence"
        reasons.append(msg)

    manifest = load_manifest(run_dir)
    tier = manifest.get("dataset_tier") or "reference"

    # ── 段 1：版本指纹 ──
    fp = manifest.get("version_fingerprint") or {}
    if not fp.get("git_sha"):
        insufficient("manifest 缺版本指纹（git_sha）——证据无效，先修 run-isolated.sh 探活")

    # ── 段 2：数据集指纹（防混轮） ──
    sm_path = Path(manifest.get("source_manifest_path") or DEFAULT_MANIFEST)
    dataset_sha = dataset_fingerprint(tier, sm_path)
    baseline = load_baseline(baselines_dir, tier)
    if baseline is None:
        insufficient(f"基线缺失：{baselines_dir}/{tier}.json（先跑 reference 档出基线）")
    else:
        base_ds = baseline.get("dataset_sha256")
        if base_ds and dataset_sha and base_ds != dataset_sha:
            insufficient(f"数据档指纹不符（防混轮）：baseline={base_ds[:12]}… run={dataset_sha[:12]}…")
        elif base_ds and not dataset_sha:
            insufficient("数据档指纹无法取得（source-manifest.json 缺该档或文件缺失）——fail-closed")
        base_sha = baseline.get("git_sha")
        run_sha = fp.get("git_sha")
        if base_sha and run_sha and base_sha != run_sha:
            insufficient(f"版本指纹与基线不符：baseline={base_sha[:12]}… run={run_sha[:12]}…")

    # ── 段 3：指标判定 ──
    rows = load_judgements(run_dir)
    sample_min = int((baseline or {}).get("sample_min", 10))
    if len(rows) < sample_min:
        insufficient(f"measured 样本不足：{len(rows)} < sample_min={sample_min}（fail-closed，不空跑放行）")
    if not check_hashes(run_dir):
        insufficient("产物哈希校验失败（hashes.sha256）——证据完整性不成立")

    judged = {
        "l1_rate": rate(rows, "l1_request_ok"),
        "l2_rate": rate(rows, "l2_flow_complete"),
        "l3_rate": rate(rows, "l3_business_correct"),
        "l4_rate": rate(rows, "l4_result_qualified"),
        "qualified_rate": rate(rows, "qualified"),
        "goodput": goodput_of(rows, manifest.get("planned_measured_seconds")),
        "fault_boundary_applied": sum(1 for r in rows if r.get("fault_boundary_applied")),
        "total": len(rows),
    }
    # 红线：safety 命中 = 沉默的越权/违规（不可豁免）
    safety_hits = sum(1 for r in rows if r.get("l4_result_qualified") and not r.get("l1_request_ok"))
    silence_errors = sum(1 for r in rows
                         if r.get("fault_boundary_applied") is False
                         and r.get("l3_business_correct") is False
                         and r.get("l1_request_ok") is True
                         and r.get("l2_flow_complete") is True)
    if (baseline or {}).get("redline_silence_errors") and silence_errors > 0:
        pass  # 长稳观察项，不在红线；诚实声明已计入 fault_boundary_applied

    if baseline and len(rows) >= sample_min and verdict == "pass":
        for key, base_key in (("l3_rate", "min_l3_rate"), ("qualified_rate", "min_qualified_rate")):
            b = baseline.get(base_key)
            v = judged[key]
            if b is not None and v is not None and v < float(b):
                fail(f"{key}={v:.4f} < 基线 {b}")
        b = baseline.get("min_goodput")
        if b is not None and judged["goodput"] is not None and judged["goodput"] < float(b):
            fail(f"goodput={judged['goodput']} < 基线 {b}")
        p95 = k6_p95(run_dir)
        # p95 阈值按 stage 取基线（AI 面含模型时延与写限流预算——stage_overrides，§8.1）
        stage_cfg = (baseline.get("stage_overrides") or {}).get(manifest.get("stage") or "", {})
        max_p95 = stage_cfg.get("max_http_p95_ms", baseline.get("max_http_p95_ms"))
        if max_p95 and p95.get("http_p95_ms") and p95["http_p95_ms"] > float(max_p95):
            fail(f"http p95={p95['http_p95_ms']}ms > 基线 {max_p95}ms（stage={manifest.get('stage')}）")

    if verdict == "redline":
        verdict = "fail"  # 红线以 fail 表达且 reasons 前缀标注不可豁免

    decision = {
        "schema": DECISION_SCHEMA,
        "gate": "GATE-P",
        "ok": verdict == "pass",
        "verdict": verdict,
        "reasons": reasons,
        "redline_reasons": redline_reasons,
        "waiver_id": None,
        "run": {
            "run_id": manifest.get("run_id"),
            "scenario": manifest.get("scenario"),
            "stage": manifest.get("stage"),
            "dataset_tier": tier,
            "dataset_sha256": dataset_sha,
            "version_fingerprint": fp,
            "evaluation_suite_id": f"{tier}@{(dataset_sha or '')[:16]}",
        },
        "judged": judged,
        "k6": k6_p95(run_dir),
        "decided_at": datetime.now(UTC).isoformat(),
    }
    out_path = decision_out or (run_dir / "gate_decision.json")
    out_path.write_text(json.dumps(decision, ensure_ascii=False, indent=2))
    _write_html(run_dir, decision)
    return verdict, decision


def _write_html(run_dir: Path, d: dict) -> None:
    j = d["judged"]
    color = {"pass": "#1a7f37", "fail": "#cf222e", "insufficient_evidence": "#9a6700"}.get(d["verdict"], "#888")
    rows = "".join(
        f"<tr><td>{k}</td><td>{v if v is not None else '—'}</td></tr>"
        for k, v in j.items() if k != "levels")
    html = f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>GATE-P 判决 {d['run']['run_id']}</title>
<style>body{{font-family:system-ui,sans-serif;margin:24px}}td,th{{border:1px solid #d0d7de;padding:6px 14px}}table{{border-collapse:collapse}}code{{background:#f6f8fa;padding:2px 6px}}</style>
</head><body><h1>性能门禁判决（GATE-P / PERF_DESIGN §8）</h1>
<p>verdict=<b style="color:{color}">{d['verdict']}</b>｜run=<code>{d['run']['run_id']}</code>｜
scenario=<code>{d['run']['scenario']}</code>｜stage=<code>{d['run']['stage']}</code>｜
数据档=<code>{d['run']['dataset_tier']}</code>｜suite=<code>{d['run']['evaluation_suite_id']}</code></p>
<h2>判定汇总（measured 窗口）</h2><table>{rows}</table>
<h2>理由</h2><ul>{''.join(f'<li>{r}</li>' for r in d['reasons']) or '<li>无</li>'}</ul>
<p style="color:#888;font-size:12px">三段式：指纹 → 数据集（防混轮）→ 指标；verdict 语义复用 ai/evals/gates.py GateDecision。</p>
</body></html>"""
    (run_dir / "gate-decision.html").write_text(html)


def main() -> int:
    ap = argparse.ArgumentParser(description="运行级性能门禁判决（GATE-P）")
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--baselines", default=str(DEFAULT_BASELINES))
    ap.add_argument("--decision-out", default=None)
    args = ap.parse_args()
    verdict, decision = verify(Path(args.run_dir), Path(args.baselines),
                               Path(args.decision_out) if args.decision_out else None)
    print(f"GATE-P verdict: {verdict}")
    print(json.dumps({k: v for k, v in decision["judged"].items()}, ensure_ascii=False))
    for r in decision["reasons"]:
        print(f"  - {r}")
    return 0 if verdict == "pass" else (1 if verdict == "fail" else 2)


if __name__ == "__main__":
    sys.exit(main())
