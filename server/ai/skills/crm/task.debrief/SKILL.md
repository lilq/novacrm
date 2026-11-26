---
skill_id: task.debrief
version: v1
domain: crm
agents: [a3_project]
tools_allow: [crm.task.create]
max_effect: CONFIRM_WRITE
autonomy_default: L0
execution_mode: normal
queue_class: batch
data_classes: [L1, L2]
context_budget_tokens: 8000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 会议/拜访纪要整理（说话人分离转写 → 行动项/承诺抽取 → task.create 提案；C-R02。任务提案一律 CW 人确认，发送对外一律人工）
author: nova-core
approved_by: pending-review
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
任务执行走 task.create 的 CW Plan（人确认后建任务），本 skill 不直接写任何业务数据；
说话人分离状态由 ASR 通道如实标记（diarization），模型不得推测说话人身份。

# acceptance

- golden 20 例：行动项内容命中（关键动词+对象）与 quote 逐字回指准确率 ≥ 0.8
- 降级：LLM 不可用 → 原文前 500 字兜底纪要 degraded=true（不静默）；行动项丢失即丢失，不编造
- 落点：纪要 → CrmActivity 时间线；行动项 → task.create 的 CW Plan 提案（人确认；去重 = 同源同内容不重复提案）
