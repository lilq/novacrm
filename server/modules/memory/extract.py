"""记忆抽取（I7；AI_MEMORY_DESIGN §6 步骤 1）：LLM 从成员输入中产出 ≤5 条候选。

- 输入只有成员消息（拜访/沟通文本）与锚定对象；不含 Agent 自己的输出、卡片正文或历史记忆原文
- 输出候选走 modules.memory.service 的同一套确定性校验（a–g）——模型只负责「找出事实」，
  「能不能落库」完全由代码决定
- 全部经 infra.llm_gateway（100% 过 Gateway）；模型不可用 → 任务失败、不落任何记忆
"""
from __future__ import annotations

from infra.memory_registry import load_keys
from infra.llm_gateway import chat_completion
from infra.llm_json import parse_json_object

ROUTE_KEY = "*.evaluate"  # A-04：记忆候选抽取快档（生产代码只引用路由键）
AUTHOR_AGENT = "a8_coach"
MAX_TEXT_CHARS = 4000  # 喂给抽取器的成员输入上限（接口层同值校验，超出 422 而非静默裁剪）


def system_prompt(skill_body: str | None = None, exclude_keys: set[str] | None = None) -> str:
    """system = skill 正文（唯一 rubric 通道）+ 动态键白名单。

    skill_body 由组装层从 skill_loader 注入（modules 不 import ai）；未注入时用内置兜底
    （测试/脚本兼容），行为与旧版一致。exclude_keys：租户关闭/熔断的键不再提供给模型。
    """
    # 只向模型提供**本抽取器有权写**的键：键白名单与 writers 由注册表裁决（MEMORY §6 步骤 1）。
    excluded = exclude_keys or set()
    keys = {name: spec for name, spec in load_keys().items()
            if AUTHOR_AGENT in (spec.get("writers") or []) and name not in excluded}
    lines = [f"- {name}（{spec.get('scope')} 作用域）：{_DESC.get(name, '')}" for name, spec in keys.items()]
    base = (skill_body or _DEFAULT_RULES).strip()
    return base + "\n\n可用的记忆键（只能用这些；其他一律不产出）：\n" + "\n".join(lines)


_DEFAULT_RULES = """你是 NovaCRM 的记忆抽取器：从成员提供的拜访/沟通记录中，找出**字段表达不了的软知识**，产出记忆候选。
硬规则：
1) 只输出 JSON：{"candidates":[{"mem_key":"<键>","value_text":"<一句话，≤80字>","evidence":["<从原文逐字摘抄的片段>"],"anchor_refs":[{"type":"customer|project","id":"<对象id>"}]}]}
2) evidence 必须逐字来自原文；value_text 不得编造原文没有的事实、不得含手机号/证件号/邮箱
3) 业务字段能表达的内容（如决策角色、金额、日期）不要入记忆
4) 没有值得记住的内容就输出 {"candidates":[]}；最多 5 条
5) anchor_refs 只能用成员给出的对象"""


_DESC = {
    "customer.preference": "业主偏好：技术路线、品牌倾向、合作方式",
    "customer.decision_note": "决策链叙述（决策角色本身不入记忆）",
    "project.commitment": "双方承诺事项（含到期日，valid_to 用 ISO 日期）",
    "contact.comm_pref": "联系人的沟通偏好（渠道、时段）",
    "user.reply_style": "成员本人的回复风格偏好",
}


async def extract_candidates(*, tenant_id: int, run_id: int, text: str, anchors: list[dict],
                             require_serving: str | None = None,
                             skill_body: str | None = None,
                             skill_version: str = "v1",
                             skill_data_class: int | None = None,
                             exclude_keys: set[str] | None = None) -> list[dict]:
    """调 LLM 产出候选（经网关）；输出形状不对时按「无候选」处理，不抛裸异常给调用方以外的层。"""
    import json

    anchor_lines = [f"{a.get('type')}:{a.get('id')}" for a in anchors if a.get("id") is not None]
    user = (f"成员输入（唯一的事实来源）：\n{text[:MAX_TEXT_CHARS]}\n\n"
            f"可锚定对象：{', '.join(anchor_lines) or '（无）'}")
    result = await chat_completion(tenant_id=tenant_id, route_key=ROUTE_KEY,
                                  system=system_prompt(skill_body, exclude_keys),
                                  user_content=user, temperature=0.0, max_tokens=900, response_json=True,
                                  agent_id=AUTHOR_AGENT, skill_version=skill_version, run_id=run_id,
                                  require_serving=require_serving,
                                  call_data_class=skill_data_class,
                                  state_truncated=len(text) > MAX_TEXT_CHARS)  # 〔MM45〕如实申报状态是否被裁
    data = parse_json_object(result.content) or {}
    cands = data.get("candidates")
    return [c for c in cands if isinstance(c, dict)] if isinstance(cands, list) else []
