---
skill_id: mail.draft
version: v1
domain: crm
agents: [a3_project]
tools_allow: [mail.draft]
max_effect: CONFIRM_WRITE
autonomy_default: L0
execution_mode: normal
queue_class: standard
data_classes: [L1, L2]
context_budget_tokens: 6000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 话术/邮件起草（C-R08：场景事实包+客户偏好记忆+账龄分级语气→草稿；发送一律人工〔R50〕；草稿落派生层带 AI 标识）
author: nova-core
approved_by: pending-review
---

# rubric（消息起草：事实包数字照录，承诺不编造，语气按账龄分级）

输入 = 场景（payment_remind/followup/mail）+ 事实包（金额/逾期天数/合同名）+ 客户偏好记忆 + 语气。
输出 JSON：`{"subject", "body"}`——body 含称呼/事由/诉求/行动请求/落款。

判定维度：
1. **账龄分级口径**（payment_remind，分级由代码算〔R3〕）：≥90 天正式函件口径；≥60 郑重催办；
   ≥30 友好提醒；<30 临期服务口径——body 的措辞强度必须与分级一致。
2. **记忆偏好**：客户偏好记忆（如「偏好简洁」「忌晚上联系」）必须在语气与结构上体现；
   引用的记忆 id 随 references 返回。
3. **数字照录**：金额/天数/日期必须照录事实包值——不得四舍五入、不得编造新数字；
   不做任何付款承诺（承诺由销售确认后人工发出）。
4. **行动请求**：每封草稿必须有明确的下一步请求（对账/确认计划/安排会议）。

**硬约束（代码，模型不可越过）**：发送一律人工〔R50〕——AI 不出站；草稿落派生层带 AI 生成标识；
LLM 不可用 → 系统模板降级显式标记（不静默）。

# acceptance

- golden 20 例：场景适配（催收四档口径/跟进/邮件）与数字照录准确率 ≥ 0.8
- 采纳率/修改率出数：反馈闭环（LE-P0-1 ai_feedback）承载
- 落点：ai_derived（kind=draft.{scene}）+ 前端可编辑草稿卡（AI 标识）——发送由人
