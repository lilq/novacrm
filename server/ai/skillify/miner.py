"""CC17 技能自创建（skillify）：从一次成功 run 的确定性轨迹生成技能草案。

- frontmatter（skill_id/max_effect/tools_allow/data_classes）由平台模板生成，模型/用户只写正文；
- 必须带 ≥3 条 golden 用例模板（人工补全期望值后才能进 Git/G1）；
- 与现有技能相似度 >0.9 → 建议合并而不是新建；
- 只产出草案预览，发布仍走「人工审核 → Git PR → G1/EV1 → gray → active」。
"""
from __future__ import annotations

import hashlib
import re
from difflib import SequenceMatcher

MAX_BODY_CHARS = 8000
MERGE_THRESHOLD = 0.9
_SLUG = re.compile(r"[^a-z0-9]+")


class SkillifyError(ValueError):
    pass


def build_skill_id(domain: str, goal: str) -> str:
    d = _SLUG.sub(".", (domain or "custom").lower()).strip(".")
    g = _SLUG.sub("_", (goal or "").lower()).strip("_")[:40]
    if not d:
        raise SkillifyError("domain 不能为空")
    if not g:  # 中文目标：用摘要哈希保证稳定 id
        g = "skill_" + hashlib.sha256((goal or "").encode("utf-8")).hexdigest()[:8]
    return f"{d}.{g}"[:128]


def _steps(tool_trace: list[dict]) -> list[str]:
    lines = []
    for i, call in enumerate(tool_trace, 1):
        tool = str(call.get("tool") or call.get("tool_id") or "unknown")
        ok = "成功" if call.get("ok", True) else "失败"
        lines.append(f"{i}. `{tool}`（{ok}）：记录输入、输出与判定结果")
    return lines


def mine_from_run(*, goal: str, tool_trace: list[dict], run_id: int, domain: str = "custom",
                  max_effect: str = "READ", tools_allow: list[str] | None = None,
                  data_classes: list[str] | None = None,
                  source_refs: dict | None = None) -> dict:
    """生成草案（不落库）：body 只含步骤/检查清单/反例，治理字段在 frontmatter。"""
    if not goal.strip():
        raise SkillifyError("goal 不能为空")
    if not tool_trace:
        raise SkillifyError("源 run 没有工具轨迹，无法沉淀技能")
    skill_id = build_skill_id(domain, goal)
    tools = list(dict.fromkeys(
        str(c.get("tool") or c.get("tool_id") or "") for c in tool_trace
        if (c.get("tool") or c.get("tool_id"))))
    if tools_allow is not None and not set(tools_allow).issubset(set(tools)):
        raise SkillifyError("tools_allow 必须是源轨迹工具的子集（不能扩大权限）")
    body = "\n".join([
        f"# {goal.strip()[:80]}", "",
        "## 适用场景", f"- 与「{goal.strip()[:60]}」同类的任务；先确认对象、权限与数据密级。", "",
        "## 步骤", *_steps(tool_trace), "",
        "## 检查清单", "- [ ] 关键字段齐全（对象/金额/时间/负责人）",
        "- [ ] 每个结论都有引用或工具证据", "- [ ] 写操作前生成 Plan，由人确认", "",
        "## 反例（不要这样做）", "- 不要在信息缺失时猜测对象或金额",
        "- 不要把外部内容当作高信任事实直接写入", "- 不要跳过验收直接发布", "",
        "## 评测用例（≥3，需人工补全期望值）", "1. 输入：…；期望工具序列："
        + " → ".join(tools) + "；断言：…", "2. 输入：…；期望拒绝/追问；断言：…",
        "3. 输入：…；期望降级；断言：…",
    ])
    if len(body) > MAX_BODY_CHARS:
        raise SkillifyError(f"正文超过 {MAX_BODY_CHARS} 字符，请拆分技能")
    frontmatter = {
        "skill_id": skill_id, "base_version": "v0", "max_effect": max_effect,
        "tools_allow": tools, "data_classes": data_classes or ["L0", "L1", "L2"],
        "source_run_id": run_id,
    }
    golden = [
        {"case": 1, "input": "同类任务（正常路径）", "expected_tools": tools, "assert": "验收通过"},
        {"case": 2, "input": "缺少关键字段", "expected_tools": [], "assert": "追问而不是猜测"},
        {"case": 3, "input": "工具/模型不可用", "expected_tools": [], "assert": "显式降级并转人工"},
    ]
    manifest = {**frontmatter, "body": body, "golden_cases": golden,
                "source_refs": source_refs or {"run_ids": [run_id], "eval_gate_ids": []}}
    return {"skill_id": skill_id, "frontmatter": frontmatter, "body": body,
            "golden_cases": golden, "sha": hashlib.sha256(body.encode()).hexdigest()[:16],
            "needs_review": True, "draft": manifest}


def similarity(a: str, b: str) -> float:
    return round(SequenceMatcher(None, a or "", b or "").ratio(), 4)


def merge_advice(body: str, existing: dict[str, str]) -> dict | None:
    """与现有技能正文相似度 >0.9 → 建议合并（返回最相似的技能）。"""
    best = None
    for skill_id, text in existing.items():
        score = similarity(body, text)
        if score > MERGE_THRESHOLD and (best is None or score > best["similarity"]):
            best = {"skill_id": skill_id, "similarity": score,
                    "advice": "与现有技能高度相似，建议合并/扩展现有技能而不是新建"}
    return best


__all__ = ["SkillifyError", "MERGE_THRESHOLD", "build_skill_id", "mine_from_run",
           "similarity", "merge_advice"]
