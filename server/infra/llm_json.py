"""LLM 结构化输出的 JSON 解析（I6；招标抽取 / 语音纪要 / 标书起草 / 分析报告共用）。

模型即使被要求「只输出 JSON」也会偶发带 ```json 围栏、前后寒暄或截断。此前各处直接
`re.search(r"\\{.*\\}", raw, re.S)` + `json.loads`：截断或夹带说明时抛 JSONDecodeError，
而调用方只接了 LlmUnavailable——任务体裸崩。统一在此做围栏剥离 + 括号配平，失败返回 None。
"""
from __future__ import annotations

import json
import re

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.S | re.I)


def parse_json_object(text: str | None) -> dict | None:
    """从模型输出里取第一个配平的 JSON 对象；取不到或不是对象返回 None（不抛异常）。"""
    if not text:
        return None
    s = _FENCE.sub("", text.strip()).strip()
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except (ValueError, TypeError):
        pass
    start = s.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(s)):
            ch = s[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(s[start:i + 1])
                        return obj if isinstance(obj, dict) else None
                    except ValueError:
                        break
        start = s.find("{", start + 1)
    return None


def squash(text: str | None) -> str:
    """比对用归一化：去掉全部空白——OCR 常吞掉中文与数字间的空格（「2026-12-20 17:00」→「2026-12-2017:00」）。"""
    return re.sub(r"\s+", "", text or "")
