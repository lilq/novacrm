"""页面上下文 → 记忆锚点（纯函数；ai/ 与 api/ 共用，放 infra/ 避免层次越界）。

记忆检索只能从**已授权对象**出发（MEMORY §7.1）：模型不能自造锚点，锚点由服务端从页面上下文
解析，再交 memory.search / visible_anchors 做权限复核。这里只做字段归一，不做任何鉴权。
"""
from __future__ import annotations

# 页面上下文可能用字符串键或 CRM obj_type 数字（1 线索 / 2 客户 / 3 商机，见 crm_routes）
_OBJ_TYPE = {
    "crm_customer": "customer", "customer": "customer", "2": "customer",
    "crm_opportunity": "project", "opportunity": "project", "project": "project", "opp": "project", "3": "project",
    "crm_contact": "contact", "contact": "contact",
}
_KEYS = (
    ("customer_id", "customer"),
    ("contact_id", "contact"),
    ("project_id", "project"),
    ("opp_id", "project"),
    ("opportunity_id", "project"),
)
MAX_ANCHORS = 5


def anchors_from_context(context: dict | None) -> list[dict]:
    """从页面上下文提取锚点 [{type, id}]；id 必须是数字串（bigint 契约），去重且最多 5 个。"""
    if not isinstance(context, dict):
        return []
    out: list[dict] = []
    seen: set[str] = set()

    def add(atype: str, raw) -> None:
        s = str(raw or "").strip()
        if not s.isdigit():
            return
        key = f"{atype}:{s}"
        if key in seen:
            return
        seen.add(key)
        out.append({"type": atype, "id": s})

    for field_name, atype in _KEYS:
        add(atype, context.get(field_name))
    mapped = _OBJ_TYPE.get(str(context.get("obj_type") or "").strip().lower())
    if mapped:
        add(mapped, context.get("obj_id"))
    return out[:MAX_ANCHORS]


def memory_eligible_text(text: str) -> bool:
    """自动抽取的输入门槛：过短或明显是提问/检索语句时不触发（避免把问答当软知识抽取）。

    模型侧仍会按 rubric 输出空候选；这里只是成本与噪声的第一道闸。"""
    t = (text or "").strip()
    if len(t) < 20:
        return False
    if len(t) <= 100 and (t.endswith(("?", "？")) or any(k in t for k in ("怎么办", "为什么", "如何", "是什么"))):
        return False
    return True


__all__ = ["MAX_ANCHORS", "anchors_from_context", "memory_eligible_text"]
