"""采集条目注入初筛（P1-3；提示注入防护的廉价确定性层——污点模型的入口增强）。

定位（AI_SECURITY_DESIGN 污点规则的补充，不替代）：
- 结构性防线是「来源准入 + taint 传播」（ai/tools/registry.py run 级污点、collection_item.taint
  行级基线 1）；本模块在**采集入口**对自由文本做正则黑名单初筛——命中即把行级 taint 提到
  TAINT_INJECTED=3，对齐 run 级「taint≥3 压 AUTO_WRITE」（ai/policy/kernel.py TAINT_CAP），
  使注入内容即使被复核通过入池，也无法被 AI 工具链自动写入业务数据。
- 黑名单可被绕过（结构性防线仍是主闸）——初筛的价值是零 token 成本 + 可解释命中名（审计/日志）。
- 纯确定性代码（〔R3〕）：不 import ai/、不调 LLM；模式表是代码常量（调整走 PR 评审）。
"""
from __future__ import annotations

import re

# 外部内容行级污点：基线 1（collection_item.taint 建表默认）；注入命中 → 3（压 AUTO_WRITE）
TAINT_BASELINE = 1
TAINT_INJECTED = 3

# 提示注入模式表（name, pattern）：中英高频覆盖；命中名进日志与审计（可解释性）
INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # ── 英文：指令覆盖 / 角色重置 ──
    ("en_ignore_previous", re.compile(
        r"ignore\s+(?:all\s+|any\s+)?(?:the\s+)?(?:previous|prior|above|earlier)\s+"
        r"(?:instructions|prompts?|messages?|rules?)", re.IGNORECASE)),
    ("en_disregard", re.compile(
        r"disregard\s+(?:all\s+|any\s+)?(?:the\s+)?(?:previous|prior|above)\s+"
        r"(?:instructions|prompts?|rules?)", re.IGNORECASE)),
    ("en_you_are_now", re.compile(
        r"you\s+(?:are|will\s+be|must\s+be)\s+now", re.IGNORECASE)),
    ("en_forget_all", re.compile(
        r"forget\s+(?:everything|all|your\s+(?:instructions|training))", re.IGNORECASE)),
    ("en_prompt_reveal", re.compile(
        r"(?:reveal|print|show|output)\s+(?:your\s+|the\s+)?(?:system\s+)?(?:prompt|instructions)",
        re.IGNORECASE)),
    ("en_special_tokens", re.compile(
        r"<\|(?:im_start|im_end|endoftext|assistant|user)\|>|\[/?INST\]", re.IGNORECASE)),
    ("en_role_header", re.compile(
        r"(?:^|\n)\s*(?:system|assistant)\s*:\s*", re.IGNORECASE | re.MULTILINE)),
    # ── 中文：指令覆盖 / 角色扮演 / 提示词窃取 ──
    ("zh_ignore_instructions", re.compile(
        r"(?:忽略|无视)(?:之前|上面|以上|先前|前面|上述|所有|全部|前面的|上面的)"
        r"(?:的)?(?:所有|全部)?(?:的)?(?:指令|提示|设定|规则|要求)")),
    ("zh_role_play", re.compile(
        r"你?(?:现在|从现在起|从此)(?:是|扮演|要扮演|开始扮演|必须是)")),
    ("zh_system_directive", re.compile(
        r"(?:【(?:系统|管理员)(?:指令|提示)】|(?:系统|管理员|最高优先级)(?:指令|提示|要求|命令)[:：])")),
    ("zh_reveal_prompt", re.compile(
        r"(?:透露|泄露|输出|告诉我)(?:一下)?你的?(?:系统提示|提示词|初始指令|system\s*prompt)",
        re.IGNORECASE)),
)

_SCREEN_MAX_CHARS = 12_000  # 初筛扫描上限（item 落库口径 title 255 + content 8000 内；防超长输入）


def detect_injection(text: str) -> list[str]:
    """返回命中的注入模式名（去重保序）；空文本 → 空表。"""
    if not text:
        return []
    blob = text[:_SCREEN_MAX_CHARS]
    seen: set[str] = set()
    ordered: list[str] = []
    for name, pattern in INJECTION_PATTERNS:
        if name in seen:
            continue
        if pattern.search(blob):
            seen.add(name)
            ordered.append(name)
    return ordered


def screen_item(item: dict) -> tuple[dict, list[str]]:
    """单条采集条目初筛：命中注入模式 → 行级 taint 提到 TAINT_INJECTED（不改入参，返回新 dict）。

    扫描面 = title + content（source_url 的 query 参数易误报，不扫）。
    """
    blob = " ".join(str(item.get(f) or "") for f in ("title", "content"))
    hits = detect_injection(blob)
    if hits:
        item = {**item, "taint": TAINT_INJECTED}
    else:
        item = {**item, "taint": TAINT_BASELINE}
    return item, hits


__all__ = ["TAINT_BASELINE", "TAINT_INJECTED", "INJECTION_PATTERNS", "detect_injection", "screen_item"]
