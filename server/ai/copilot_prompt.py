"""M0 意图路由的提示词/关键词/JSON 解析（W3.4 拆分，纯逻辑，无 IO/DB）。

从 `ai/copilot.py` 抽出；copilot 通过导入复用，`from ai.copilot import _keyword_classify...` 仍可用。
"""

from __future__ import annotations

import json
import re

# SKILL 源严重序（kernel Effect 枚举的放宽方向）——cap 取「允许该工具的所有 skill 中最宽松上限」：
# M0 编排 run 是多个 skill 的组合面，取最严会把未被某 skill 引用的合法用途误伤；SKILL.md 的
# max_effect 本身即治理签署值，最宽松者已足够收窄（SKILLS §7.2 tools_allow ⊆ 注册表已有机检）。
# 上限/宽松序与 ai.contracts.EFFECT_ORDER 同源：FORBIDDEN < READ < CONFIRM_WRITE < AUTO_WRITE
_EFFECT_ORDER = ["FORBIDDEN", "READ", "CONFIRM_WRITE", "AUTO_WRITE"]


def _tool_skill_caps() -> dict[str, "Effect"]:
    """tool_id → 所属 skill 的 max_effect 上限（B-W01 SKILL 源生产注入；2026-11-28 核查修复）。

    SKILL.md 的 tools_allow 反向索引：每个工具的 SKILL 源 = 引用它的 skill 中最宽松的
    max_effect（None = 无 skill 引用 → SKILL 源不启用，同旧口径）。进程内缓存一次——
    SKILL.md 变更是发布事件〔R96〕，运行期不热更（overlay 才是运行期收窄通道）。"""
    from functools import lru_cache

    @lru_cache(maxsize=1)
    def _build() -> dict[str, "Effect"]:
        from ai.policy.kernel import Effect
        from ai.skill_loader import load_skills

        caps: dict[str, tuple[int, Effect]] = {}
        try:
            skills = load_skills()
        except Exception:  # SKILL 目录损坏：SKILL 源不启用（判定链其余四源仍生效）
            return {}
        for sk in skills.values():
            try:
                eff = Effect(sk.max_effect)
            except ValueError:
                continue  # lint 会在 CI 拦非法枚举；此处跳过不让坏行打死整个索引
            rank = _EFFECT_ORDER.index(eff.value) if eff.value in _EFFECT_ORDER else 0
            for tid in sk.tools_allow or []:
                if tid not in caps or rank > caps[tid][0]:
                    caps[tid] = (rank, eff)
        return {tid: eff for tid, (_r, eff) in caps.items()}

    return _build()


def system_prompt(catalog: list[dict]) -> str:
    """意图分类器指令段（预算校验在 run_copilot：SYSTEM≤30%）。"""
    tools = json.dumps(catalog, ensure_ascii=False)
    return (
        "你是 NovaCRM M0 主 Agent 的意图路由器。你不执行任何写操作，只输出「意图提案」JSON。\n"
        f"可用工具（唯一合法集合，禁止输出集合外的 tool_id）：{tools}\n"
        "输出 JSON 结构：\n"
        '{"intents":[{"tool_id":"<工具ID>","args":{仅允许该工具 args_schema 中的字段},"evidence":"从用户原文逐字摘抄的一段（非空，必须原文存在）"}],'
        '"clarify":null 或 "需要向用户确认的问题"}\n'
        "硬规则：\n"
        "1) evidence 必须逐字来自用户原文；args 的每个取值必须来自原文或 context，不得编造\n"
        "2) 意图不明确 → intents=[] 并给出 clarify；宁可不猜\n"
        "3) 涉金额/投标要素等关键值，必须在原文中有对应字面\n"
        "4) 只输出 JSON，不要解释\n"
        "5) 内容型字段（crm.record.create 的 content、crm.activity.create 的 content、"
        "crm.lead.create 的 remark 等）若用户原文未写明具体内容 → intents=[] 并在 clarify 中"
        "反问（例：请描述这次跟进的具体内容——做了什么、客户说了什么）；"
        "**禁止把项目名/时间等既有信息拼凑成内容字段**——验收会把拼凑判为幻觉并打回"
    )


# ---------------- 确定性关键词兜底（分类器失败时的双保险，AI_DESIGN §4.2） ----------------

_KEYWORD_RULES: list[tuple[tuple[str, ...], str]] = [
    (("任务", "提醒", "待办", "截止", "安排"), "crm.task.create"),
    (("跟进", "回访", "拜访", "沟通", "电话", "会谈"), "crm.activity.create"),
    (("要素", "开标时间", "招标方式", "预计投标", "投标时间", "补全"), "crm.opportunity.update"),
]


def _keyword_classify(text: str, context: dict | None) -> list[dict]:
    ctx = context or {}
    out: list[dict] = []
    for keywords, tool_id in _KEYWORD_RULES:
        if not any(k in text for k in keywords):
            continue
        evidence = text[:120]
        if tool_id == "crm.task.create":
            args: dict = {"title": text[:100].strip()}
            m = re.search(r"(20\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})", text)
            if m:
                args["deadline"] = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}T09:00:00"
            if ctx.get("activity_type") and ctx.get("activity_type_id"):
                args["related"] = {"obj_type": int(ctx["activity_type"]), "obj_id": int(ctx["activity_type_id"])}
            out.append({"tool_id": tool_id, "args": args, "evidence": evidence})
        elif tool_id == "crm.activity.create":
            if ctx.get("activity_type") and ctx.get("activity_type_id"):
                out.append({"tool_id": tool_id, "args": {
                    "activity_type": int(ctx["activity_type"]), "activity_type_id": int(ctx["activity_type_id"]),
                    "content": text[:500],
                }, "evidence": evidence})
        else:  # crm.opportunity.update：v1 兜底只定位对象，要素取值留给人确认时补
            if ctx.get("opp_id"):
                out.append({"tool_id": tool_id, "args": {"opp_id": int(ctx["opp_id"])}, "evidence": evidence})
    return out


# ---------------- LLM 意图分类 ----------------

def _parse_json(content: str) -> dict:
    import re as _re

    text = _re.sub(r"<think>.*?</think>", "", content.strip(), flags=_re.S).strip()
    if text.startswith("```"):
        text = _re.sub(r"^```(?:json)?\s*", "", text)
        text = _re.sub(r"```\s*$", "", text)
    m = _re.search(r"\{.*\}", text, _re.S)
    if not m:
        raise ValueError(f"LLM 输出中未找到 JSON 对象（拒收）：{content[:150]}…")
    data = json.loads(m.group(0))
    if not isinstance(data, dict):
        raise ValueError("LLM 输出必须是 JSON 对象")
    return data


def _grounded(sval: str, text: str, ctx_values: set[str]) -> bool:
    """单值接地判定（title/content 提炼型字段）：实体级校验（从 copilot.py 拆出保持棘轮）。

    防幻觉的本质是「不得引入原文没有的实体」：
    - 红线：含数字的段（金额/日期/编号）必须逐字来自原文/上下文——编造数字是 grounding 要拦的核心；
    - 中文按 2 字步进切段（re.findall 非重叠，天然与中文双字词对齐），命中比例 ≥0.6 视为合理提炼；
    - 逐字在原文/上下文仍是最优先。"""
    if sval in text or sval in ctx_values:
        return True
    segs = re.findall(r"[0-9A-Za-z][0-9A-Za-z:.\-T ]*|[\u4e00-\u9fff]{2}", sval)
    if not segs:
        return sval[:2] in text
    for g in [g for g in segs if re.search(r"\d", g)]:  # 数字/日期段：任一编造即不接地
        if g.strip() not in text and g.strip() not in ctx_values:
            return False
    cjk = [g for g in segs if not re.search(r"\d", g)]
    if not cjk:
        return True
    return sum(1 for g in cjk if g in text) / len(cjk) >= 0.6


def _human_guidance(problems: list[str]) -> str:
    """验收失败的行动指引（人类可读）：reject_reasons 是技术明细（审计口径），
    用户需要的是「为什么不行 + 我该补充什么」。按问题类型映射，不逐字翻译黑话。"""
    joined = "；".join(problems)
    if "grounding" in joined and any(k in joined for k in ("memo", "content", "remark")):
        return ("AI 需要具体的跟进内容才能记录——你现在的描述里只有对象与时间，没有写明这次跟进做了什么。"
                "请补充内容（如：客户关注什么、达成了什么、下一步是什么）后重试。")
    if "citations" in joined or "回指" in joined:
        return ("AI 给出的依据与你的原文不符（可能拼凑了原文没有的内容），已被验收拦截。"
                "请更具体地描述——写明对象、动作与内容，AI 将按你的原文提取。")
    if "grounding" in joined:
        return "AI 提案里有原文/上下文中没有的取值，已被验收拦截。请补充或修正相关描述后重试。"
    return "产出未通过验收：请更具体地描述你的意图（对象 + 动作 + 内容）后重试。"


__all__ = ["_EFFECT_ORDER", "_tool_skill_caps", "system_prompt", "_keyword_classify", "_parse_json",
           "_grounded", "_human_guidance"]
