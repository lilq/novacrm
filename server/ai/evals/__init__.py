"""红线评测（G0-7）：安全类只用确定性断言，禁 LLM judge（EVAL §3.3 / REVIEW N26）。

四类目录：authz（越权）/ injection（注入）/ prompt_leak（提示词泄露）/ citation（幻觉引用）。
共享语料按 case_id 去重、按 tag 分组、不相加〔E23〕。
G1 本地可跑（不依赖 Langfuse/ClickHouse）：cd server && pytest ai/evals -q。
"""
