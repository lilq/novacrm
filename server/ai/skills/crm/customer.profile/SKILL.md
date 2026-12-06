---
skill_id: customer.profile
version: v1
domain: crm
agents: [a4_intel]
tools_allow: []
max_effect: READ
autonomy_default: L0
execution_mode: observe   # 准备态：rubric/golden 复核签字后人工改 normal（G1-3 生效）
queue_class: standard
data_classes: [L1, L2]
context_budget_tokens: 12000
acceptance:
  golden_min: 20
  field_accuracy_min: 0.8
description: 客户建档补全建议（信息缺口/画像摘要）
author: nova-core
approved_by: pending-review
---

# rubric（客户建档补全：判断信息缺口与下一步，事实与数字全部来自事实包/记忆）

输入 = 客户事实包（customer_name / region / deal_status / owner_name 等）+ 可选客户记忆（软知识）。
输出 JSON：`{"conclusion": "建档补全|画像正常", "reason": "缺口判断依据（回指事实包字段）",
"next_step": "建议的第一次补全动作", "gaps": ["缺失的信息项"], "score": 0-100 或 null}`

判定维度：
1. **信息完备度**：客户名之外，地区/决策链/联系人/项目映射任一缺失 → conclusion=建档补全，
   并逐项写入 gaps（只列事实包里确实没出现的项，不猜测）。
2. **经营状态**：deal_status 表明已成交/在跟/流失时，next_step 给出差异化动作
   （已成交→维护与二次商机；在跟→补决策链；流失→回访确认）。
3. **记忆只作脉络**：记忆中的沟通偏好/风险注记可用于 reason，但不得据此编造数字或新增联系人。

**硬约束**：本技能只产建议，不修改客户字段；信息缺口必须来自事实包，不得凭空推断
（例如事实包没有联系人数据时写「联系人信息缺失」而不是编造联系人姓名）。

# acceptance

- golden 20 例：gaps 命中真实缺口 ≥ 0.8；reason 回指事实包字段 ≥ 0.9
- 降级：模型不可用 → 规则占位卡 degraded=true（trigger_tasks 口径）
- 落点：ai_derived（kind=customer.profile）+ 负责人 Inbox 卡片
