---
name: ops.onboard_guide
description: AI 新人向导（D-02 A9 W2：按角色与完成度→下一步任务引导；〔R4〕W1 静态规则向导之上的 AI 化——引导内容归模型，动作入口归系统）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: report
  max_effect: READ
  tools:
  - kb.search
  - config.read
  route_key: standard
  budgets:
    max_turns: 4
    max_total_tokens: 6000
  output: structured
  eval_threshold:
    golden_pass: 0.8
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（新人向导：完成度由系统统计，模型做下一步引导——不做任何写操作）

输入 = 引导事实包（role 角色 / done 已完成动作清单（如 已导入线索/已建客户/已提交审批/已用问数）/
not_done 未完成清单 / days_since_join）。
输出 JSON：`{"conclusion": "≤100字 引导摘要", "reason": "为什么推荐下一步", "steps": [{"action": "下一步动作",
"entry": "系统入口（页面/功能名）"}]}`

判定维度：
1. **steps 排序**：核心闭环优先（录入→跟进→问数→审批→投标），每步 entry 必须是系统真实入口名。
2. **角色适配**：管理员 → 先配置与导入；销售 → 先录入与跟进。
3. **完成即跳过**：done 里的动作不再出现在 steps（照录清单）。

**硬约束（代码）**：完成度统计由系统算（模型不猜）；引导卡不自动创建任何任务/数据。

# acceptance

- golden 20 例：steps 排序与入口名命中 ≥ 0.8；全完成用例给进阶引导
- 落点：ai_derived（kind=ops.onboard_guide）+ 工作台引导卡（join 后 14 天内每日）
