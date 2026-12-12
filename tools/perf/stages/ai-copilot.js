// Copilot 对话业务流（WS 流式：受理 202 → ai.stream.begin→delta*→end，PERF_DESIGN §5.2）。
// 推荐速率 ≤0.1 req/s：受 chat.assistant 的 kb.search 工具限流约束（6 次/60s，首跑实证）——
// 超预算的 run 会以 end status=error 诚实失败；受理 POST 另受写限流域 60/min 约束。
// TTFT/TPOT 由 lib/segments.js 统一口径计算（空 delta 帧不充当首字）。
// 订阅顺序红线（tools/e2e/stream_e2e_test.py 首跑实证）：先连 WS 等订阅就绪、再受理 POST——
// 受理后后台任务立刻发帧，先 POST 后连 WS 会丢 begin/早期 delta，L2 判定会系统性误判。
// L2 流程完成 = begin→delta*→end 全序列；L3 = 回答非空且 end 无 error；server_run_id 供对账。
import ws from "k6/ws";
import { authHeaders } from "./base.js";

let seq = 0;

export default {
  name: "ai-copilot",
  slo: { ttft_ms: 3000 }, // 〔R55〕首字 P95 ≤3s 的单次实测口径

  // 多轮（e2-multiturn 调用 opts.turns>1）：同一会话连发 N 问，TTFT 曲线反映上下文增长
  flow(sess, ctx) {
    seq += 1;
    const turns = (ctx.opts && ctx.opts.turns) || 1;
    const timeoutMs = (ctx.opts && ctx.opts.streamTimeoutMs) || 30000;
    const out = { request_ok: true, flow_complete: true, business_correct: true, result_qualified: true, safety_clean: true };
    const stream = [];
    const H = authHeaders(sess);

    for (let t = 1; t <= turns && out.request_ok; t++) {
      const question = t === 1
        ? "用一句话介绍什么叫客户公海以及什么时候线索会回收进公海"
        : `第${t}轮：再用一句话解释什么是商机阶段推进`;
      const runIdHolder = { runId: null };
      const frames = [];
      let done = false;
      let accepted = false;
      const tTurn0 = Date.now(); // TTFT/TPOT 的时刻基准 = 本轮受理起点（相对口径，PERF_DESIGN §4.3）

      // k6 ws 语义：connect 回调即「open」本身（无 open 事件），回调返回时会话关闭——
      // 必须以活跃 timer 保活。受理经 setInterval 延迟 50ms（给服务端 pubsub 订阅留缓冲，
      // 首跑实证：open 内立即受理会在订阅完成前受理，mock 流 ~0.2s 发完 → 帧全丢）。
      ws.connect(`${ctx.cfg.wsBase}?token=${sess.token}&X-Tenant-Id=${sess.tenantId}`, { headers: {} }, (socket) => {
        socket.on("message", (raw) => {
          try {
            const ev = JSON.parse(raw);
            const rid = runIdHolder.runId;
            if (ev.type && ev.type.startsWith("ai.stream.") && (rid === null || ev.run_id === rid)) {
              frames.push({ tMs: Date.now() - tTurn0, ev });
              if (ev.type === "ai.stream.end") { done = true; socket.close(); }
            }
          } catch { /* 非 json 帧忽略 */ }
        });
        const iv = socket.setInterval(() => {
          if (accepted) return;
          accepted = true; // interval 不清除（accepted 守卫防重；end 帧 close 会话）
          const acc = ctx.http.post(`${ctx.cfg.base}/ai/copilot/chat`,
            JSON.stringify({ text: question, context: { page: "P05" } }), H);
          if (acc.status !== 202) {
            out.request_ok = acc.status !== 429; // 受理限流 = 真实背压（诚实响应）
            out.error = `accept http ${acc.status}`;
            if (acc.status === 429) out.fault_window = { declared_degraded: true, verified_facts_hit: false };
            if (acc.status === 403) out.safety_clean = false;
            socket.close();
            return;
          }
          try { runIdHolder.runId = (acc.json().data || {}).run_id || null; } catch { runIdHolder.runId = null; }
          socket.setTimeout(() => { done = true; }, timeoutMs); // 流未在时限内 end → 流程未完成（诚实）
        }, 50);
      });

      for (const f of frames) {
        if (f.ev.type === "ai.stream.delta") stream.push({ content: f.ev.delta || "", tMs: f.tMs });
      }
      const kinds = frames.map((f) => f.ev.type);
      out.flow_complete = out.flow_complete
        && kinds.includes("ai.stream.begin") && kinds.includes("ai.stream.end");
      if (!out.flow_complete && !out.error) {
        out.error = `ws frames=${frames.length} kinds=${JSON.stringify(kinds.slice(0, 4))} acc=${accepted}`;
      }
      // end 帧契约：{status: "ok" | "error", error?: string}（api/routes/copilot.py）
      const errFrame = frames.find((f) => f.ev.type === "ai.stream.end"
        && (f.ev.status === "error" || f.ev.error));
      if (errFrame) {
        out.result_qualified = false;
        const msg = String(errFrame.ev.error || "");
        if (msg.includes("频繁") || msg.includes("rate")) {
          // 工具级限流（如 kb.search 6 次/60s）= 服务端声明背压（记 fault_window，判据不吞）
          out.fault_window = { declared_degraded: true, verified_facts_hit: false };
        }
        out.error = `end error: ${msg.slice(0, 120)}`;
      }
      if (runIdHolder.runId && t === 1) out.server_run_id = runIdHolder.runId;
    }
    // L3：全部轮次非空回答（且未在受理/收帧层失败）
    const text = stream.map((s) => s.content).join("");
    out.business_correct = out.business_correct && out.request_ok && text.trim().length >= 10;
    return { ...out, stream };
  },
};
