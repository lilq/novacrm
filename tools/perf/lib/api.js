// 业务指标注册表（NOVA_REGISTRY）+ 判定发射（PERF_DESIGN §5.4〔P4/P5〕）。
// 「场景 → 业务指标 → 判定输入」集中声明；新增业务流只扩注册表。
// 纯函数层：selfcheck.mjs 可导入（不依赖 k6）。

export const NOVA_REGISTRY = {
  crm: {
    label: "CRM 主线（线索→立项→跟进）",
    metrics: ["list_p95_ms", "detail_p95_ms", "write_ok_rate", "rls_denied_total"],
    judgeInputs: ["request_ok", "flow_complete", "business_correct", "result_qualified"],
  },
  "ai-copilot": {
    label: "Copilot 对话（WS 流式）",
    metrics: ["ttft_ms", "tpot_ms", "plan_recorded_rate", "stream_end_rate"],
    judgeInputs: ["request_ok", "flow_complete", "business_correct", "result_qualified", "stream"],
  },
  "ai-kb": {
    label: "KB 问答（RAG 检索）",
    metrics: ["ask_p95_ms", "citation_rate", "degraded_declared_rate"],
    judgeInputs: ["request_ok", "flow_complete", "business_correct", "result_qualified", "fault_window"],
  },
  "ai-nl2sql": {
    label: "AI 问数",
    metrics: ["ask_p95_ms", "exec_ok_rate", "insufficient_declared_rate"],
    judgeInputs: ["request_ok", "flow_complete", "business_correct", "result_qualified", "fault_window"],
  },
  bid: {
    label: "投标（申请/草稿链）",
    metrics: ["chain_p95_ms", "request_created_rate"],
    judgeInputs: ["request_ok", "flow_complete", "business_correct", "result_qualified"],
  },
};

// 逐笔判定 JSON 行（对账通道：server/scripts/perf_reconcile.py 用 server_run_id 对 llm_calls/ai_plan 落库记录）。
// k6 console.log 输出到 stdout，由 run-isolated.sh 重定向落盘 judgements.jsonl。
export function emitJudgement(runContext, stage, caseId, judgement, elapsedMs, extra = {}) {
  console.log("EMIT_JUDGEMENT " + JSON.stringify({
    server_run_id: runContext.serverRunId || null,
    run_id: runContext.runId || null,
    window: runContext.window || "measured",
    stage,
    case_id: caseId,
    elapsed_ms: elapsedMs,
    ...judgement,
    ...extra,
  }));
}
