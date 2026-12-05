"""知识入库的数据密级自动判定（AI_KB_DESIGN §4.2 第 5 步 / TOOLS §6.1）。

口径：**词表/正则确定性判定，只能上调不下调**（TOOLS〔D43〕判定优先级：确定性 > 人工标注 > 模型建议）。
- 入参 declared（上传时人工选择的 1–4）与正文检测结果取 max；
- L4（身份证/银行卡/护照）命中只标记，不修改正文——检索层 data_class_max 默认 3，
  L4 文档永不进入任何 prompt（TOOLS §6.1 L4 恒禁），审核人可据此决定是否驳回；
- 身份证/银行卡走校验位验证（避免把 18 位雪花 ID 误判成个人信息），护照走格式；
- 本模块是纯函数（无 IO），供 service 入库、审核建议、单测三处复用。
"""
from __future__ import annotations

import re

# 候选抽取（校验位在 _valid_* 中做，降低误报：雪花 ID/合同编号不是个人信息）
_ID_CANDIDATE = re.compile(r"(?<!\d)(\d{17}[\dXx])(?!\d)")
_BANK_CANDIDATE = re.compile(r"(?<!\d)(\d(?:[ -]?\d){14,18})(?!\d)")
_PASSPORT_CANDIDATE = re.compile(r"(?<![A-Za-z0-9])([EeGgDdSsPp]\d{8})(?![A-Za-z0-9])")
_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")

# 身份证省级行政区前缀（GB/T 2260；雪花 ID 的首两位通常不在这些值，降低误报）
_ID_PROVINCE = {
    "11", "12", "13", "14", "15", "21", "22", "23", "31", "32", "33", "34", "35", "36", "37",
    "41", "42", "43", "44", "45", "46", "50", "51", "52", "53", "54", "61", "62", "63", "64", "65",
    "71", "81", "82", "91",
}
# 银行卡 BIN 前缀（Visa/Mastercard/UnionPay/JCB/Discover/Amex）
_CARD_PREFIXES = ("4", "51", "52", "53", "54", "55", "62", "34", "37", "35", "6011", "65")

_L3_KEYWORDS = (
    "标书正文", "投标报价", "报价明细", "成本测算", "成本价", "底价", "中标价",
    "回款计划", "审定意见", "合同金额", "毛利率", "利润测算", "保证金金额",
)
_L2_KEYWORDS = (
    "报价", "成本", "回款", "合同", "预算", "费用", "薪酬", "绩效", "客户名单",
    "联系方式", "投标保证金",
)

LEVEL_LABEL = {0: "L0 公开", 1: "L1 内部", 2: "L2 受限", 3: "L3 机密", 4: "L4 敏感个人信息"}

_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CHECK = "10X98765432"


def _valid_id(value: str) -> bool:
    """GB 11643 校验位（18 位）+ 省级前缀，避免把 18 位业务编号误判为身份证。"""
    if not re.fullmatch(r"\d{17}[\dXx]", value):
        return False
    if value[:2] not in _ID_PROVINCE:
        return False
    total = sum(int(value[i]) * _ID_WEIGHTS[i] for i in range(17))
    return _ID_CHECK[total % 11] == value[17].upper()


def _valid_bank(value: str) -> bool:
    """Luhn 校验 + 卡组织 BIN 前缀（15–19 位；分组空格/短横先剥离）。"""
    digits = re.sub(r"\D", "", value)
    if not 15 <= len(digits) <= 19:
        return False
    if not digits.startswith(_CARD_PREFIXES):
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _l4_hits(text: str) -> list[tuple[str, str]]:
    """返回 [(类别, 样例原文)]（身份证/银行卡/护照）。"""
    out: list[tuple[str, str]] = []
    out += [("身份证号", m.group(1)) for m in _ID_CANDIDATE.finditer(text) if _valid_id(m.group(1))]
    out += [("银行卡号", m.group(1)) for m in _BANK_CANDIDATE.finditer(text) if _valid_bank(m.group(1))]
    out += [("护照号", m.group(1)) for m in _PASSPORT_CANDIDATE.finditer(text)]
    return out


def _mask(value: str) -> str:
    if len(value) <= 4:
        return "*" * len(value)
    return f"{value[:2]}{'*' * (len(value) - 4)}{value[-2:]}"


def scan_sensitive(text: str, limit: int = 20) -> list[dict]:
    """敏感信息扫描（审核辅助：返回类别/次数/掩码样例，不返回原文）。"""
    body = text or ""
    hits: list[dict] = []
    l4 = _l4_hits(body)
    for name in ("身份证号", "银行卡号", "护照号"):
        vals = [v for n, v in l4 if n == name]
        if vals:
            hits.append({"category": name, "level": 4, "count": len(vals),
                         "samples": [_mask(v) for v in vals[:3]]})
    phones = _PHONE.findall(body)
    if phones:
        hits.append({"category": "手机号", "level": 3, "count": len(phones),
                     "samples": [_mask(v) for v in phones[:3]]})
    return hits[:limit]


def detect_data_class(text: str) -> tuple[int, list[str]]:
    """返回 (检测密级 1–4, 命中依据)。无命中 → L1（一般内部资料）。"""
    body = text or ""
    reasons: list[str] = []
    level = 1
    for name, _ in _l4_hits(body):
        level = 4
        reasons.append(f"L4:{name}")
    if _PHONE.search(body):
        level = max(level, 3)
        reasons.append("L3:手机号")
    if level < 3:
        for kw in _L3_KEYWORDS:
            if kw in body:
                level = 3
                reasons.append(f"L3:{kw}")
                break
    if level < 2:
        for kw in _L2_KEYWORDS:
            if kw in body:
                level = 2
                reasons.append(f"L2:{kw}")
                break
    return level, reasons


def effective_data_class(declared: int | None, text: str) -> tuple[int, list[str]]:
    """人工申报与自动检测取 max（只能上调）；返回 (生效密级, 检测依据)。"""
    detected, reasons = detect_data_class(text)
    declared = int(declared or 2)
    if declared not in (1, 2, 3, 4):
        declared = 2
    return max(declared, detected), reasons
