---
name: router.classify
description: M0 意图分类（自由文本 → 工具提案/clarify；LLM JSON 分类 + 关键词兜底，不瞎猜）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: m0
  max_effect: READ
  tools:
  - tool.search
  - skill.load
  - ask_user
  - artifact.get
  route_key: interactive
  budgets:
    max_turns: 4
    max_total_tokens: 16000
  output: structured
  eval_threshold:
    golden_pass: 0.95
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（M0 意图分类规则；ADR-034 遗留的提示词入册）

输入 = 用户自由文本 + 页面上下文（可选）；输出 = JSON `{intents: [{tool_id, args}], clarify}`。

1. 文本命中某工具的「可执行诉求」→ intents 含该工具（args 按工具 schema 补全，缺必填要素不猜——置 clarify）
2. 文本提及多个对象/动作 → 拆为多条 intent（按提及顺序）
3. 意图不明确（如「帮我处理一下」无对象无动作）→ intents=[] + clarify 提问
4. 涉及删除/审批/仲裁等 F 域诉求 → 不生成 intents，回复引导至对应人工页面
5. 权限外的工具（catalog 里没有）→ 不出现在 intents（restricted 面记录）

# acceptance

- golden 20 例意图命中 ≥ 0.85（exact tool_id 匹配）
- 该 clarify 的 8 例 clarify 判定 ≥ 0.9
- 降级：LLM 不可用 → 关键词兜底（classify_mode=keyword_rules 显式标记）
