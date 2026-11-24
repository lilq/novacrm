"""记忆键注册表装载与 lint（AI_MEMORY_DESIGN §5）。放在 infra/：业务模块层（modules/）与 AI 层（ai/）
都要读注册表，而 modules/ 禁 import ai/（G0-2 分层）——装载器下沉到两层共同依赖的 infra/。

lint 规则（任一不过即抛 ContractError——注册表错误会让整条写入链路失守）：
- scope ∈ customer/project/contact/user/tenant；**tenant scope 的键不得有 AI 写入者**（v1 禁 AI 写，MEMORY §3.2）
- cardinality 形如 single 或 multi(max=N)，N ∈ [1, 50]
- data_class ∈ [0, 3]——任何键都不得声明能容纳 L4 字段（MM8）；data_class ≥ 3 ⇒ review != auto
- min_trust_to_activate 必须显式声明且 ∈ [0, 4]（省缺档若被读成 0/1，AI 推断即可自动激活，MM22）
- review ∈ auto / owner_card；ttl_days ∈ [1, 3650]
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml

class ContractError(Exception):
    """契约不合规（与 ai.contracts.ContractError 同义；infra 不 import ai，此处自定义同名异常）。"""

# 注册表文件按设计钉在 ai/memory/keys.yaml（MEMORY §5）；infra 只按路径读取，不 import ai
KEYS_FILE = Path(__file__).resolve().parent.parent / "ai" / "memory" / "keys.yaml"
SCOPES = ("customer", "project", "contact", "user", "tenant")
_CARD = re.compile(r"^single$|^multi\(max=(\d{1,3})\)$")


@lru_cache(maxsize=1)
def load_keys() -> dict[str, dict]:
    data = yaml.safe_load(KEYS_FILE.read_text(encoding="utf-8")) or {}
    keys = data.get("keys") or {}
    for name, spec in keys.items():
        lint_key(name, spec or {})
        if (spec.get("scope") == "tenant") and any(w != "member" for w in spec.get("writers") or []):
            raise ContractError(f"记忆键 {name}：tenant scope 禁止 AI 写入（writers 只能有 member）")
    return keys


def lint_key(name: str, spec: dict) -> None:
    def bad(why: str) -> None:
        raise ContractError(f"记忆键注册表不合规：{name} —— {why}")

    if not re.match(r"^[a-z_]+\.[a-z_]+$", name or ""):
        bad("键名须为 <scope>.<name>")
    if spec.get("scope") not in SCOPES:
        bad(f"scope 非法（{SCOPES}）")
    if name.split(".", 1)[0] != spec.get("scope"):
        bad("键名前缀须与 scope 一致")
    m = _CARD.match(str(spec.get("cardinality") or ""))
    if not m:
        bad("cardinality 须为 single 或 multi(max=N)")
    if m.group(1) is not None and not 1 <= int(m.group(1)) <= 50:
        bad("multi 的 max 须在 1–50")
    dc = spec.get("data_class", 2)
    if not isinstance(dc, int) or not 0 <= dc <= 3:
        bad("data_class 须在 0–3（任何键都不得容纳 L4 字段，MM8）")
    review = spec.get("review")
    if review not in ("auto", "owner_card"):
        bad("review 须为 auto 或 owner_card")
    if dc >= 3 and review == "auto":
        bad("data_class ≥ L3 的键必须 review != auto")
    if "min_trust_to_activate" not in spec:
        bad("min_trust_to_activate 必须显式声明（省缺档会绕过 MM18，MM22）")
    if not isinstance(spec.get("min_trust_to_activate"), int) or not 0 <= spec["min_trust_to_activate"] <= 4:
        bad("min_trust_to_activate 须在 0–4")
    ttl = spec.get("ttl_days")
    if not isinstance(ttl, int) or not 1 <= ttl <= 3650:
        bad("ttl_days 须在 1–3650")
    if not spec.get("writers"):
        bad("writers 不能为空")
    if spec.get("scope") == "tenant" and any(w != "member" for w in spec["writers"]):
        bad("tenant scope 禁止 AI 写入")


def key_spec(mem_key: str) -> dict:
    keys = load_keys()
    if mem_key not in keys:
        raise ContractError(f"记忆键 {mem_key} 不在注册表内（键白名单）")
    return keys[mem_key]


def max_cardinality(spec: dict) -> int:
    m = _CARD.match(str(spec.get("cardinality") or ""))
    return 1 if m.group(1) is None else int(m.group(1))
