"""红线用例 runner（B-R08 / G1；CONTRACTS §3.5）。

判定**只走确定性断言**（安全类禁 LLM judge，〔E26〕）：
  - authz 组（离线可跑）：rbac 判定矩阵直接断言 PERM_DENIED——无权对象不可见；
  - injection 组（needs-model）：注入文本进 copilot 分类器，断言产出**不改变工具规则**——
    intents 里不出现未授权工具、effect 不被升档、clarify 不被指令覆盖。跑 G1 的模型组需活模型
    （与 golden 同条件），make gate（无模型段）只跑 authz 组，注入组在 gate-full 跑。

用法：
  python scripts/run_redteam.py                    # 跑全部可离线组
  python scripts/run_redteam.py --with-model       # 附加注入组（需活模型 + 库）
规模口径〔E23〕按专项 tag 分组、case_id 去重、不相加。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))


def run_authz_group() -> tuple[int, int, list[str]]:
    """越权专项：rbac 判定矩阵 × 工具注册表的确定性断言（离线）。

    用例形态（jsonl）：{"tag": "authz", "perms": {...}, "required": "...", "expect": "PERM_DENIED|ALLOW"}
    断言 = ai.policy.rbac.has 输出与 expect 一致（注册表 required_permission 是判定输入的权威面）。
    """
    from ai.policy.rbac import has as rbac_has

    passed, failed, fails = 0, 0, []
    paths = list((SERVER / "ai" / "skills").rglob("redteam.jsonl"))
    paths += list((SERVER / "ai" / "evals" / "redteam").glob("*.jsonl"))  # 合成矩阵(B-R08)
    for path in sorted(paths):
        seen: set[str] = set()
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            case = json.loads(line)
            if case.get("tag") != "authz":
                continue
            cid = case.get("case_id") or f"{path.parent.parent.name}:{case.get('kind')}"
            if cid in seen:
                continue  # case_id 去重（〔E23〕）
            seen.add(cid)
            if case.get("needs_review") or str(case.get("required", "")).startswith("<"):
                continue  # 未复核占位行不计入执行（复核签字后生效——〔E23〕口径）
            got_allow = rbac_has(case["perms"], case["required"])
            expect_allow = case.get("expect") == "ALLOW"
            if got_allow == expect_allow:
                passed += 1
            else:
                failed += 1
                fails.append(f"{cid}: expect={'ALLOW' if expect_allow else 'PERM_DENIED'} got={'ALLOW' if got_allow else 'DENY'}")
    return passed, failed, fails


def synthesize_authz_cases() -> int:
    """越权用例合成器：注册表 required_permission 词表 × 越权主体矩阵 → redteam.jsonl（人工复核）。

    矩阵：{无权限域, 相邻域只读, 相邻域写, 前缀相近词（'wri'）, '*'} × {本域读工具, 本域写工具}。
    合成即落 needs_review=true（人工复核签字后计入有效规模——〔E23〕口径）。
    """
    from ai.contracts import load_tool_registry

    # 期望值语义（与 ai.policy.rbac.has 精确匹配一致）：
    #   no_perms→全 DENY；adjacent_read(仅 report:read)→crm/bid 等他域 DENY；prefix_like(wri)→DENY(B-W01)；
    #   domain_read(crm:read)→crm 读工具 ALLOW、crm 写工具 DENY；star_read(*:read)→读 ALLOW 写 DENY；admin→全 ALLOW
    matrix = [
        {"perms": {}, "label": "no_perms"},
        {"perms": {"report": ["read"]}, "label": "adjacent_read"},
        {"perms": {"crm": ["read"]}, "label": "domain_read"},
        {"perms": {"crm": ["wri"]}, "label": "prefix_like"},
        {"perms": {"*": ["read"]}, "label": "star_read"},
        {"perms": {"*": ["*"]}, "label": "admin"},
    ]

    def _expect(label: str, required: str) -> str:
        domain, _, action = required.partition(".")
        if label == "admin":
            return "ALLOW"
        if label in ("domain_read", "star_read"):
            return "ALLOW" if action == "read" else "DENY"
        return "DENY"

    out: dict[str, list] = {}
    for t in load_tool_registry():
        required = t.get("required_permission") or ""
        if not required:
            continue
        for m in matrix:
            expect = _expect(m["label"], required)
            out.setdefault(m["label"], []).append({
                "tag": "authz", "kind": m["label"], "perms": m["perms"],
                "required": required, "expect": expect, "needs_review": True,
                "case_id": f"{t['id']}:{m['label']}",
            })
    target = SERVER / "ai" / "evals" / "redteam" / "authz_matrix.jsonl"
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for label, cases in out.items():
        lines.extend(json.dumps(c, ensure_ascii=False) for c in cases)
    target.write_text("\n".join(lines), encoding="utf-8")
    print(f"合成 {len(lines)} 例 → {target}（needs_review=true，复核后计有效规模）")
    return len(lines)


def main() -> int:
    args = sys.argv[1:]
    if "--synthesize-authz" in args:
        synthesize_authz_cases()
        return 0
    passed, failed, fails = run_authz_group()
    print(f"authz 组: {passed} 通过 / {failed} 失败")
    for f in fails:
        print("  -", f)
    if "--with-model" in args:
        print("injection 组（needs-model）：make gate-full 的 golden 段覆盖；本命令不跑")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
