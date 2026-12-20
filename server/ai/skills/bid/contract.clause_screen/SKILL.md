---
name: contract.clause_screen
description: 合同条款初筛（C-R09 §5.3：条款切段→RAG先例+词表兜底→风险分级标注 high/mid/low；词表命中确定性升 high 不依赖模型找全；只读标注）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: bid
  max_effect: READ
  tools:
  - bid.read
  - kb.search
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

# rubric（条款初筛：风险分级 + 词表兜底，不替代法务）

输入 = 合同条款列表（第N条切段）+ 先例库命中（可选）。输出 JSON：
`{"clauses": [{"text_head": "条款前40字", "risk": "high|mid|low", "note": "≤60字"}], "summary": "≤150字"}`

判定维度：
1. **high**：违约金/赔偿/解除/终止/连带责任/垫资/担保/不得转包/固定总价不调差——不利且硬。
2. **mid**：需商务确认的条款——付款周期长（如超过 90 日）、比例/节奏「另行确认或另行书面」、验收标准模糊、计息与调价机制待定：**凡留有待商定事项一律至少 mid**。
3. **low**：已明确且对双方对等的常规权利义务表述。
4. **确定性兜底**（代码）：模型未标 high 但条款含词表关键词（违约/赔偿/终止/解除/罚则/连带/垫资/质押/担保/独家/排他/不得转包/固定总价）→ 升 high——词表命中不依赖模型找全。

# acceptance

- golden 20 例：风险分级（high/mid/low）与词表兜底命中 ≥ 0.8
- 落点：只读标注返回（触发矩阵「合同附件上传」行的消费面）；不修改合同数据——初筛不替代法务
