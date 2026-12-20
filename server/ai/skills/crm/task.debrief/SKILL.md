---
name: task.debrief
description: 会议/拜访纪要整理（说话人分离转写 → 行动项/承诺抽取 → task.create；C-R02。L1 试点租户 + ff_auto_write
  + GATE-2 时自动建任务（72h 可撤销），其余回落 CW 人确认；发送对外一律人工）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: crm
  max_effect: AUTO_WRITE
  tools:
  - crm.task.create
  - task.recordOutcome
  - agent_interrupt
  - ai.derived.write
  - crm.task.read
  - memory.search
  route_key: batch
  budgets:
    max_turns: 4
    max_total_tokens: 8000
  output: structured
  eval_threshold:
    golden_pass: 0.8
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（纪要整理：行动项必须带逐字来源，判断归模型、执行归 Plan）

输入 = 转写稿（说话人分离时带 `[说话人N]` 前缀）。输出 JSON：
`{"summary", "points", "commitment", "risks", "next_step", "action_items": [{"content", "owner", "due", "quote"}]}`

判定维度（按顺序，quote 必须逐字回指转写稿）：
1. **行动项**：转写稿中明确的「要做的事」——承诺了要提供/确认/推进的事项、留下的待办。
   content 一句话可执行；owner 优先取说话人名（「张总说…」→ owner_hint=张总），无法确定填 null；
   due 取稿中日期表述（ISO8601 归一，无则 null）；**quote 必须是转写稿的逐字片段（≤60 字）**。
2. **承诺**：客户单方面承诺的事项（提供资料/确认条件/推进内部流程）——单独落 commitment。
3. **无行动项**：纯信息同步无待办 → action_items=[]（不编造）。
4. **说话人分离不可用**（无 [说话人N] 前缀）：owner 一律 null，并在 summary 开头加「（未分离说话人）」。

**硬约束（代码，模型不可越过）**：quote 不在转写稿逐字出现 → 该行动项被丢弃并计数（防编造）；
任务执行：L1 试点租户且 ff_auto_write 生效时走 auto_applied（72h 可撤销），否则回落 task.create 的 CW Plan（人确认后建任务）；
说话人分离状态由 ASR 通道如实标记（diarization），模型不得推测说话人身份。

# acceptance

- golden 20 例：行动项内容命中（关键动词+对象）与 quote 逐字回指准确率 ≥ 0.8
- 降级：LLM 不可用 → 原文前 500 字兜底纪要 degraded=true（不静默）；行动项丢失即丢失，不编造
- 落点：纪要 → CrmActivity 时间线；行动项 → task.create（L1 试点 auto_applied/其余 CW Plan；去重 = 同源同内容不重复提案）
