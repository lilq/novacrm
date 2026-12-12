#!/usr/bin/env python3
"""调试：解析某次 run 的逐笔判定行（开发用；正式聚合在 verify-run.py）。"""
import json
import sys

run_dir = sys.argv[1] if len(sys.argv) > 1 else "."
rows = []
for line in open(f"{run_dir}/k6-stdout.log", errors="replace"):
    if 'msg="EMIT_JUDGEMENT ' not in line:
        continue
    body = line.split('msg="EMIT_JUDGEMENT ', 1)[1]
    out = []
    esc = False
    for ch in body:
        if esc:
            out.append(ch)
            esc = False
            continue
        if ch == "\\":
            out.append(ch)
            esc = True
            continue
        if ch == '"':
            break
        out.append(ch)
    try:
        rows.append(json.loads("".join(out).replace('\\"', '"')))
    except ValueError:
        pass
m = [r for r in rows if r.get("window") == "measured"]
print(f"rows={len(rows)} measured={len(m)}")
if m:
    print(json.dumps(m[0], ensure_ascii=False)[:600])
    from collections import Counter
    print("l4:", Counter(str(r.get("l4_result_qualified")) for r in m))
    print("errors:", Counter(str(r.get("error"))[:60] for r in m if r.get("error")))
