---
name: lead.evaluate
description: 线索评估（判断归模型，落派生层；规则只留硬约束——必填缺失/黑名单/资质不符）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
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

# rubric（线索评估：判断由模型下，证据回指事实包）

输入 = 线索事实包（project_name / status / intent_amount / region / owner_user_id / tender_code /
duplicate_candidates）。输出 JSON：
`{"conclusion": "A类|B类|C类", "reason": "...", "next_step": "...", "score": 0-100,
  "duplicate": {"is_duplicate": true|false, "candidate_ids": ["..."]}}`

判定维度（按顺序，reason 里必须带证据回指）：
1. **信息完备度**：project_name 具体工程语义 vs 泛称；intent_amount 是否给出；region 是否明确。
   三缺二以上 → score ≤ 40 且 conclusion=C类（信息不足，先补全再培育）。
2. **意向强度**：intent_amount ≥ 500 万 → 高意向（+30）；100–500 万 → 中（+15）；< 100 万或缺失 → 0。
3. **跟进状态**：status=1 跟进中（+10）；2 培育中（+5，next_step=培育节奏建议）；0 待处理（next_step=尽快联系）。
4. **查重判断（判断归模型，执行归人）**：duplicate_candidates 里的项目名/招标编号与本线索
   高度一致（编号相同或项目名高度相似）→ duplicate.is_duplicate=true 并列 candidate_ids
   （source:id），reason 说明相似点，next_step 建议人工确认合并/关联；无候选或仅弱相似 →
   is_duplicate=false。**AI 永不自动合并/删除线索**。
5. 综合 ≥60 A类（优先跟进）、40–60 B类（培育）、<40 C类（补全信息）。

**硬约束（规则，模型不得越过）**：事实包缺 project_name → 直接 C类（不接受模型评分）。

# acceptance

- golden 20 例：结论分类（A/B/C）准确率 ≥ 0.8；reason 含事实回指比例 ≥ 0.9
- 降级：模型不可用 → 规则占位卡 degraded=true（trigger_tasks 口径）
- 落点：ai_derived（kind=lead.evaluate），卡片进负责人 Inbox
