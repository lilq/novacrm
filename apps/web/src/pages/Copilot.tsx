/** I4/I5 Copilot 面板（P01 增强）：自由文本 → M0 意图路由 → 提案卡（人确认→确定性执行）。
 * 口径：M0 不直接写库——CONFIRM_WRITE 写意图 I5 起单轨落 ai_plan（ADR-019），确认走
 * /ai/gov/plans/{id}/accept|reject；AI 录入等遗留 capture 卡仍走 /ai/actions/{id}/confirm。 */
import { Button, Textarea } from "@/components/ui";
import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { AiBadge, DegradedNotice } from "./aiui";
import { StepupConfirm } from "@/components/StepupConfirm";
import { AiPackageCommands } from "@/components/AiPackageCommands";

interface CopilotAction {
  action_id: string; tool_id: string; description: string;
  args: Record<string, unknown>; evidence: string | null; status: string; effect: string;
  ledger?: string; // "ai_plan" = Plan 单轨（I5）；缺省 = 遗留 ai_action 卡
}
interface CopilotResp {
  run_id: string; status: string; actions: CopilotAction[];
  restricted: { tool_id: string; reason: string }[]; clarify: string | null;
  classify_mode: string; degraded: boolean; replayed?: boolean;
  reject_reasons?: string[];
}

const TOOL_LABEL: Record<string, string> = {
  "crm.task.create": "建任务",
  "crm.activity.create": "写跟进",
  "crm.opportunity.update": "补全商机要素",
};

export default function CopilotDialog({
  context, onClose,
}: {
  context?: { opp_id?: number; activity_type?: number; activity_type_id?: number };
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const [resp, setResp] = useState<CopilotResp | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [decided, setDecided] = useState<Record<string, string>>({});
  const [stepupPlan, setStepupPlan] = useState<CopilotAction | null>(null); // EV8 待授权的 plan

  // Esc 关闭对话框（与遮罩点击等效；输入框聚焦时同样生效）
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const ask = useMutation({
    mutationFn: () => api.post<CopilotResp>("/ai/copilot", { text: text.trim(), context: context ?? null }),
    onSuccess: (r) => { setErr(null); setResp(r.data); },
    onError: (e) => setErr(e instanceof ApiError ? e.message : "助手暂时不可用"),
  });

  const decide = useMutation({
    mutationFn: ({ action, confirm, stepupCode }: { action: CopilotAction; confirm: boolean;
                                                       stepupCode?: string }) => {
      // I5 单轨：copilot 写意图 = ai_plan → accept/reject；遗留 capture 卡 → 旧 confirm 端点
      if (action.ledger === "ai_plan") {
        return confirm
          ? api.post<{ status: string; error?: string }>(`/ai/gov/plans/${action.action_id}/accept`,
              { note: null, ...(stepupCode ? { stepup_code: stepupCode } : {}) })
          : api.post<{ status: string }>(`/ai/gov/plans/${action.action_id}/reject`, { note: null });
      }
      return api.post<{ status: string }>(`/ai/actions/${action.action_id}/confirm`, { confirm });
    },
    onSuccess: (r, vars) => {
      const status = r.data.status === "execution_failed" ? "execution_failed" : r.data.status;
      setDecided((m) => ({ ...m, [vars.action.action_id]: status }));
      if (status === "execution_failed") setErr(`执行失败：${(r.data as { error?: string }).error ?? "详见 AI 治理台"}`);
      void qc.invalidateQueries({ queryKey: ["tasks"] });
      void qc.invalidateQueries({ queryKey: ["inbox-todos"] });
      void qc.invalidateQueries({ queryKey: ["inbox-messages"] });
    },
    onError: (e, vars) => {
      // EV8 逐笔授权：423 STEPUP.* → 打开授权码对话框，确认后携码重提（前端不读 flag）
      if (e instanceof ApiError && e.code.startsWith("STEPUP.") && vars.confirm
          && vars.action.ledger === "ai_plan") {
        setStepupPlan(vars.action);
        setErr(null);
        return;
      }
      setErr(e instanceof ApiError ? e.message : "执行失败");
    },
  });

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-background rounded-lg p-6 w-[680px] max-h-[85vh] overflow-auto space-y-4" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between">
          <h3 className="font-medium">🤖 AI 助手（建任务 / 写跟进 / 补全要素——全部先提案、你确认才执行）</h3>
          <div className="flex items-center gap-2">
            {context && <span className="text-[10px] text-gray-400">上下文: {JSON.stringify(context)}</span>}
            <Button aria-label="关闭" onClick={onClose}
              className="w-7 h-7 rounded hover:bg-secondary text-muted-foreground text-sm">✕</Button>
          </div>
        </div>

        <Textarea
          className="w-full border rounded px-3 py-2 text-sm" rows={4}
          placeholder="例如：给客户建个任务：下周三前提交技术方案，截止2026-11-25"
          value={text} onChange={(e) => setText(e.target.value)} autoFocus
        />
        <AiPackageCommands onPick={(cmd) => setText((t) => (t ? `${t} ${cmd}` : cmd))} />
        <div className="flex items-center gap-2">
          <Button disabled={text.trim().length < 10 || ask.isPending} onClick={() => ask.mutate()}
            className="bg-primary text-white rounded px-4 py-2 text-sm disabled:opacity-50">
            {ask.isPending ? "路由解析中…" : "让助手规划"}
          </Button>
          {resp && <span className="text-xs text-gray-400">
            路由：{resp.classify_mode === "llm" ? "模型意图分类" : "规则兜底"}
            {resp.replayed ? " · 同内容重放" : ""}
          </span>}
          {resp?.degraded && <DegradedNotice reason="模型不可用——本轮为规则兜底（关键词意图分类），产出仍走人工确认" fallbackNote="模型恢复后可重新发起" />}
        </div>

        {err && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{err}</div>}

        {resp?.clarify && (
          <div className="text-sm text-amber-800 bg-amber-50 border border-amber-200 rounded px-3 py-2">❓ {resp.clarify}</div>
        )}
        {resp?.status === "failed" && (
          <div className="text-sm text-red-700 bg-red-50 rounded px-3 py-2">
            产出未通过验收（已打回一次）：
            {resp.clarify ?? "请更具体地描述你的意图（对象 + 动作 + 内容）后重试。"}
            {(resp.reject_reasons ?? []).length > 0 && (
              <span className="block mt-1 text-xs opacity-70">验收明细：{(resp.reject_reasons ?? []).join("；")}</span>
            )}
            {" "}—— 已升级人工
          </div>
        )}

        {(resp?.actions ?? []).map((a) => (
          <div key={a.action_id} className="border rounded-lg p-3 text-sm space-y-2">
            <div className="flex items-center gap-2">
              <span className="font-medium text-foreground">{TOOL_LABEL[a.tool_id] ?? a.tool_id}</span>
              <AiBadge />
              <span className="text-[10px] text-gray-400">{a.tool_id} · {a.effect}</span>
              {decided[a.action_id] && (
                <span className={`ml-auto text-xs ${decided[a.action_id] === "executed" ? "text-green-700" : decided[a.action_id] === "execution_failed" ? "text-destructive" : "text-muted-foreground"}`}>
                  {decided[a.action_id] === "executed" ? "已执行 ✓"
                    : decided[a.action_id] === "execution_failed" ? "执行失败"
                    : decided[a.action_id] === "rejected" ? "已拒绝" : decided[a.action_id]}
                </span>
              )}
            </div>
            <div className="text-muted-foreground text-xs">{a.description}</div>
            <pre className="bg-secondary rounded p-2 text-xs whitespace-pre-wrap">{JSON.stringify(a.args, null, 2)}</pre>
            {a.evidence && <div className="text-xs text-green-700">原文依据：「{a.evidence}」</div>}
            {!decided[a.action_id] && (
              <div className="flex gap-2 justify-end">
                <Button className="px-3 py-1.5 text-xs border rounded hover:bg-secondary"
                  onClick={() => decide.mutate({ action: a, confirm: false })}>拒绝</Button>
                <Button className="px-3 py-1.5 text-xs bg-green-600 text-white rounded disabled:opacity-50"
                  disabled={decide.isPending}
                  onClick={() => decide.mutate({ action: a, confirm: true })}>✅ 确认执行</Button>
              </div>
            )}
          </div>
        ))}

        {(resp?.restricted ?? []).length > 0 && (
          <div className="text-xs text-muted-foreground bg-secondary rounded p-2 space-y-1">
            {resp!.restricted.map((x, i) => (
              <div key={i}>⛔ {x.tool_id}：{x.reason}（权限/治理拒绝是正确行为，不会重试）</div>
            ))}
          </div>
        )}
      </div>
      {stepupPlan && (
        <StepupConfirm
          planId={stepupPlan.action_id}
          onCancel={() => setStepupPlan(null)}
          onConfirm={(code) => { setStepupPlan(null); decide.mutate({ action: stepupPlan, confirm: true, stepupCode: code }); }}
        />
      )}
    </div>
  );
}
