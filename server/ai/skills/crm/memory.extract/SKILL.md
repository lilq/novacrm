---
name: memory.extract
description: 记忆候选抽取（从成员拜访/沟通原文提炼软知识；只产候选，落库由确定性校验 a–g 决定）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v2
  domain: crm
  max_effect: CONFIRM_WRITE
  tools:
  - kb.write
  - memory.search
  - memory.search_scope
  route_key: batch
  budgets:
    max_turns: 4
    max_total_tokens: 6938
  output: structured
  eval_threshold:
    golden_pass: 0.95
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（记忆抽取：只找字段表达不了的软知识，evidence 必须逐字来自原文）

输入 = 成员提供的拜访/沟通原文 + 可锚定对象（customer/project）。输出严格 JSON：
`{"candidates":[{"mem_key":"<键>","value_text":"<一句话，≤80字>",
"evidence":["<原文逐字片段>"],"anchor_refs":[{"type":"customer|project","id":"<对象id>"}]}]}`。

判定维度：
1. **只产可写的键**：`mem_key` 只能取组装层动态给出的键白名单（不同部署的 writers 可能不同）；
   白名单外的键一律不产出。
2. **软知识边界**：业务字段能表达的内容（决策角色、金额、日期、阶段）不要入记忆；
   只提炼偏好、沟通习惯、承诺、决策链叙述等字段表达不了的信息。
3. **逐字证据**：每条候选至少 1 条 `evidence`，必须逐字来自原文（代码校验，不改写）。
4. **不编造**：`value_text` 不得引入原文没有的事实；不得含手机号/证件号/邮箱（源头脱敏）。
5. **数量与锚点**：最多 5 条；`anchor_refs` 只能用成员给出的对象 id；`user.*` 键（本人偏好）不需要对象锚点，输出空数组；无值得记的内容输出空数组。
6. **宁缺毋滥**：原文是纯业务流水（报价/进度/金额）时输出 `{"candidates":[]}`。

**边界示例（rubric 补充，避免把软知识误判为业务流水）**：
- 合作方式、投标形式（如不接受联合体）、报价呈现方式、会议时间与通知节奏要求 → `customer.preference`
- 本人回复结构、语气、先确认收到再给时间点、避免承诺不确定日期等习惯 → `user.reply_style`
  （无对象锚点时也可以输出；`anchor_refs` 为空数组，不要因为没有锚点而丢弃本人偏好）
- 谁拍板、谁技术把关、谁走采购流程等**决策链叙述** → `customer.decision_note`（结构化决策角色字段本身不入记忆）
- 双方承诺即使带条件，也只提炼承诺事项本身；不要把金额等可计算统计当作记忆主体

**硬约束（代码，模型不可越过）**：模型只产候选；`modules.memory.service` 的确定性校验 a–g
决定能否落库（同 run 幂等）；模型不可用 → 任务失败、不落任何记忆（不写空记忆占位）。

# acceptance

- golden 20 例：候选键命中 + evidence 逐字命中；纯业务文本 → 空候选
- 隐私：候选文本不得含手机号/证件号/邮箱（代码扫描兜底）
- 降级：LLM 不可用 → run 失败（status=2），不落半成品记忆
- EV3 乐观锁：抽取侧注入 `before_value_sha256`（attach_before_hashes，只读哈希不读正文）；
  commit 侧现行值已变 → stale_revision 拒绝（AI_MEMORY_DESIGN §6 修订链）
- EV4 消费约束：本 skill 产出的记忆是「对照线索」而非当前事实——消费面（memory.search 工具
  描述 / copilot._memory_prompt 注入协议）必须保留时效标注（recorded_at）与「现状以实测为准」
  冲突口径；对应单测 test_memory_units.py::test_memory_prompt_ev4_protocol
