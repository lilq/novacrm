/** CC6/CC7/CC9 计划、Todo、run 内问答与历史会话（从 AiTeam 拆出保持文件大小棘轮）。
 * 与移动端 `AiTeamPlanPanel` 同构：计划列表 → 批准/拒绝 → 执行 run 问答 → 会话恢复/fork。 */
import { Button, Input } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";
import { PlanCard, QuestionCard } from "./aiui";
import type { PlanData, QuestionData } from "./aiui";

interface TaskPlanRow {
  plan_id: string; run_id: string; goal: string; status: string;
  step_count: number; execute_run_id: string | null; time: string | null;
}
interface SessionRow { session_id: string; title: string; summary: string; status: string; last_message_at: string | null; last_seq: number }
interface SessionDetail { session_id: string; event_count: number; last_seq: number; visible_messages: number; summary: string }
interface QuestionResp {
  run_id: string; status: number; answered: boolean;
  question: (QuestionData & { call_id: string }) | null; answer_count: number;
}

export function AiPlanPanel() {
  const qc = useQueryClient();
  const [planRun, setPlanRun] = useState<string | null>(null);
  const [qRun, setQRun] = useState<string | null>(null);  // CC7：执行 run 的问答卡（批准后自动切换）
  const [sessionQ, setSessionQ] = useState("");
  const [sessionDetail, setSessionDetail] = useState<SessionDetail | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const taskPlans = useQuery({
    queryKey: ["task-plans"],
    queryFn: () => api.get<{ plans: TaskPlanRow[]; enabled: boolean }>("/ai/plans"),
  });
  const sessions = useQuery({
    queryKey: ["ai-sessions", sessionQ],
    queryFn: () => api.get<{ sessions: SessionRow[]; enabled: boolean }>(
      `/ai/sessions?limit=10${sessionQ ? `&q=${encodeURIComponent(sessionQ)}` : ""}`),
  });
  const planDetail = useQuery({
    queryKey: ["task-plan", planRun],
    queryFn: () => api.get<PlanData>(`/ai/runs/${planRun}/plan`),
    enabled: planRun !== null,
  });
  const question = useQuery({
    queryKey: ["run-question", qRun ?? planRun],
    queryFn: () => api.get<QuestionResp>(`/ai/runs/${qRun ?? planRun}/question`),
    enabled: (qRun ?? planRun) !== null, retry: false,
  });
  const decideTaskPlan = useMutation({
    mutationFn: ({ run, action }: { run: string; action: "approve" | "reject" }) =>
      api.post<PlanData>(`/ai/runs/${run}/plan/${action}`, action === "reject" ? { reason: "人工拒绝" } : {}),
    onSuccess: (r, vars) => {
      setMsg(vars.action === "approve"
        ? `计划已批准，执行 run：${r.data.execute_run_id ?? "-"}`
        : "计划已拒绝");
      if (vars.action === "approve" && r.data.execute_run_id) setQRun(r.data.execute_run_id);
      void qc.invalidateQueries({ queryKey: ["task-plans"] });
      void qc.invalidateQueries({ queryKey: ["task-plan", vars.run] });
      void qc.invalidateQueries({ queryKey: ["ai-runs"] });
    },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "计划操作失败"),
  });
  const answerQuestion = useMutation({
    mutationFn: ({ run, answer, optionIndex }: { run: string; answer: string; optionIndex: number | null }) =>
      api.post(`/ai/runs/${run}/answers`, { answer, option_index: optionIndex }),
    onSuccess: () => {
      setMsg("回答已提交，run 已恢复并续跑（写操作仍逐笔转提案）");
      void qc.invalidateQueries({ queryKey: ["run-question"] });
      void qc.invalidateQueries({ queryKey: ["task-plans"] });
      void qc.invalidateQueries({ queryKey: ["ai-runs"] });
    },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "回答失败"),
  });
  const openSession = async (sessionId: string) => {
    try {
      const r = await api.get<SessionDetail>(`/ai/sessions/${sessionId}/events`);
      setSessionDetail(r.data);
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "会话加载失败");
    }
  };

  return (
    <div className="space-y-2">
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}
      <div className="grid grid-cols-3 gap-3">
        <div className="bg-background rounded-lg shadow p-3 space-y-2">
          <div className="text-sm font-medium">任务计划（只读探索 → 批准 → 执行）</div>
          {taskPlans.data?.data.enabled === false && (
            <div className="text-xs text-amber-700">计划模式未开启（ff_plan_mode）</div>
          )}
          {(taskPlans.data?.data.plans ?? []).map((p) => (
            <div key={p.plan_id} onClick={() => { setPlanRun(p.run_id); setQRun(p.execute_run_id ?? null); }}
              className={`w-full text-left rounded border px-2.5 py-2 text-xs cursor-pointer ${planRun === p.run_id ? "border-indigo-300 bg-indigo-50" : "hover:bg-secondary"}`}>
              <div className="font-medium text-foreground">{p.goal}</div>
              <div className="text-gray-400 mt-0.5">{p.status} · {p.step_count} 步 · {p.time ? fmtTime(p.time) : "-"}</div>
              {p.execute_run_id && (
                <Button variant="link" className="text-xs px-0 mt-0.5"
                  onClick={(e) => { e.stopPropagation(); setQRun(p.execute_run_id); }}>执行 run 问答</Button>
              )}
            </div>
          ))}
          {!taskPlans.isLoading && !(taskPlans.data?.data.plans ?? []).length && (
            <div className="text-xs text-gray-400">暂无计划（从 AI 助手发起复杂任务时生成）</div>
          )}
        </div>
        <div className="col-span-2 space-y-2">
          {planDetail.data?.data && (
            <PlanCard data={planDetail.data.data}
              busy={decideTaskPlan.isPending}
              onApprove={() => planRun && decideTaskPlan.mutate({ run: planRun, action: "approve" })}
              onReject={() => planRun && decideTaskPlan.mutate({ run: planRun, action: "reject" })} />
          )}
          {question.data?.data.question && !question.data.data.answered && (
            <QuestionCard data={question.data.data.question}
              busy={answerQuestion.isPending}
              onAnswer={(answer, optionIndex) => qRun && answerQuestion.mutate({ run: qRun, answer, optionIndex })} />
          )}
          <div className="bg-background rounded-lg shadow p-3 space-y-2">
            <div className="text-sm font-medium">历史会话（可搜索 / 恢复查看 / 分支）</div>
            <Input className="w-full border rounded px-2 py-1.5 text-xs" placeholder="按标题/摘要搜索…"
              value={sessionQ} onChange={(e) => setSessionQ(e.target.value)} />
            {(sessions.data?.data.enabled === false) && (
              <div className="text-xs text-amber-700">会话索引未开启（ff_session_index）</div>
            )}
            {(sessions.data?.data.sessions ?? []).map((s) => (
              <Button key={s.session_id} variant="link" className="block w-full text-left text-xs"
                onClick={() => void openSession(s.session_id)}>
                {s.title || s.session_id} · {s.last_message_at ? fmtTime(s.last_message_at) : "-"}
              </Button>
            ))}
            {sessionDetail && (
              <div className="text-xs text-muted-foreground bg-secondary rounded p-2">
                会话 {sessionDetail.session_id}：事件 {sessionDetail.event_count} 条 · 可见消息 {sessionDetail.visible_messages}
                {sessionDetail.summary ? ` · 摘要：${sessionDetail.summary.slice(0, 160)}` : ""}
                <Button variant="link" className="text-xs ml-2" onClick={() => { void api.post<{ session_id: string }>(`/ai/sessions/${sessionDetail.session_id}/fork`, { at_seq: sessionDetail.last_seq }).then((x) => setMsg(`已分支会话：${x.data.session_id}`)).catch((e) => setMsg(e instanceof ApiError ? e.message : "分支失败")); }}>从此处分支</Button>
              </div>
            )}
          </div>
          {planRun && !planDetail.isLoading && !planDetail.data?.data && (
            <div className="text-xs text-gray-400">该 run 没有任务计划</div>
          )}
        </div>
      </div>
    </div>
  );
}
