---
name: win_loss.draft
description: 中标/失标复盘报告起草（报价/资质/技术/竞对/成因五维，只基于事实素材；归档必须人工确认）
license: UNLICENSED
compatibility: requires solocrm >= 0.1
metadata:
  version: v1
  domain: bid
  max_effect: READ
  tools:
  - bid.read
  - report.read
  route_key: standard
  budgets:
    max_turns: 4
    max_total_tokens: 8000
  output: structured
  eval_threshold:
    golden_pass: 0.95
    redline_pass: 1.0
  approved_by: demo@nova.cn
---

# rubric（赢输单复盘：素材没有的维度写“素材缺失”，禁止编造报价与竞对信息）

输入 = 商机事实包：估算金额、阶段、报价版本（金额/状态）、标书分册摘要、跟进时间线、
招标信息/竞对画像。输出严格 JSON：
`{"summary": "...", "price_review": "...", "qualification": "...", "technology": "...",
"competitor": "...", "reason": "..."}`。

判定维度：
1. **报价维度**：只引用素材中的报价版本与金额；不得四舍五入、不得编造中标价/控制价。
2. **资质维度**：只引用资质库/标书分册中的证书与等级；缺失写「（素材缺失，请人工补充）」。
3. **技术维度**：只引用标书技术分册的实质内容；不得虚构工艺参数或业绩。
4. **竞对维度**：只引用招标信息/竞对画像中的对手与赢点；没有对手数据时如实写缺失。
5. **成因小结**：基于前四维事实归纳，不引入素材外因果；summary ≥30 字且与维度一致。
6. **类型口径**：type=1 中标侧重赢点；type=2 失标侧重差距与短板。

**硬约束（代码，模型不可越过）**：报告落 `crm_win_loss_report` status=0 草稿 + ai_citations；
归档（report_archived / 商机终态）为人工动作，AI 永不自动归档；max_effect=READ。

# acceptance

- golden 20 例：五维覆盖率 ≥0.8；缺失维度显式标注「素材缺失」
- 素材被裁（quotes/sections/activities 超限）→ 模型须如实基于残缺事实起草，审计记 state_truncated
- 降级：LLM 不可用 → 503 显式；拒绝在终态商机上起草
