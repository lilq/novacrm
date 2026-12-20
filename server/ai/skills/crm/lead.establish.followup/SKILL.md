---
name: lead.establish.followup
description: A2 立项管道（D-01：立项确认后——撞单校验结果判定→关联建议→缺失补全清单；立项本身已由人确认（C-R01），管道只产出补强建议，永不改写四对象）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v2
  domain: crm
  max_effect: READ
  tools:
  - crm.lead.read
  route_key: standard
  budgets:
    max_turns: 4
    max_total_tokens: 8000
  output: structured
  eval_threshold:
    golden_pass: 0.8
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（立项管道：撞单事实由规则查好，模型判定「真撞单 vs 可共存」并给补全清单）

输入 = 立项事实包（四对象摘要 + dup_candidates 撞单候选（确定性 ilike 查询）+ related_customers
相似客户 + missing_fields 缺失字段清单（代码检测））。
输出 JSON：`{"conclusion": "≤100字 立项健康度", "reason": "判定依据（引用候选名与缺失项）",
"collision": "none|similar|risk", "related_suggestion": "关联建议（关联到哪个已有客户/商机 或 新建无冲突）",
"missing_to_fill": ["缺失字段→补全建议"]}`

判定维度：
1. **撞单判定**（按序判，输出唯一值）：
   dup_candidates 为空 → **none**；
   非空且事实包含 related_customers 且候选项目名与**本立项项目名**高度相似（共享主要名词）→ **similar**；
   非空且候选项目名与本立项项目名**仅弱相似或属不同业主的同区域项目** → **risk**（提示走撞单申请）。
   判定必须引用候选的原文项目名；不确定时从严判 risk。
2. **关联建议**：related_customers 有高相似客户 → 建议「关联已有客户档案」（给客户名）；
   否则「新档案无冲突」。
3. **补全清单**：missing_to_fill 逐条「缺失字段 → 建议动作」（如 缺预计投标时间 → 请与客户确认
   投标窗口）；缺失项由代码检测（照录，不新增）。
4. **永不改写**：本 skill 只产建议——四对象由人确认创建（C-R01）；任何修改走 Plan 由人确认。

**硬约束（代码，模型不可越过）**：撞单候选由确定性查询产出（fn_group_dedup/ilike）；
缺失字段检测由代码完成；跨租户数据不进入上下文（集团级查重结果只给脱敏名——〔R8〕）。

# acceptance

- golden 20 例：collision 三值判定、关联建议与补全清单命中 ≥ 0.8
- 降级：模型不可用 → 规则占位卡（collision 按 dup_candidates 非空直接标 risk，degraded=true）
- 落点：ai_derived（kind=lead.establish.followup）+ 立项人卡片
