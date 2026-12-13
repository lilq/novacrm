/** CC6/CC7 计划与问答面板（移动端；与 PC AiTeam「计划与问答」同构）。
 * 从 AiTeamScreens 拆出：只读计划 → 批准（创建执行 run）/拒绝；run 内提问 → 回答恢复。 */
import React, { useCallback, useState } from "react";
import { ScrollView, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiGet, apiPost } from "../api/client";
import { PlanCard, QuestionCard } from "../components/aiui";
import type { PlanData, QuestionData } from "../components/aiui";
import { colors, extraColors } from "../theme/tokens";
import { AiEcosystemPanel } from "./AiEcosystemPanel";
import { AiManagedConfigPanel, AiSkillDraftsPanel } from "./AiOpsPanels";

interface TaskPlanRow {
  plan_id: string; run_id: string; goal: string; status: string;
  step_count: number; execute_run_id: string | null; time: string | null;
}
interface QuestionResp {
  run_id: string; status: number; answered: boolean;
  question: (QuestionData & { call_id: string }) | null; answer_count: number;
}
interface SessionRow {
  session_id: string; title: string; summary: string;
  last_message_at: string | null; last_seq: number;
}
interface SessionDetail {
  session_id: string; event_count: number; last_seq: number;
  visible_messages: number; summary: string;
}

const fmtTime = (s: string | null) => (s ? s.slice(0, 16).replace("T", " ") : "-");

export function AiTeamPlanPanel() {
  const [rows, setRows] = useState<TaskPlanRow[]>([]);
  const [sessions, setSessions] = useState<SessionRow[]>([]);
  const [sessionQ, setSessionQ] = useState("");
  const [detail, setDetail] = useState<PlanData | null>(null);
  const [question, setQuestion] = useState<QuestionData | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [sessionDetail, setSessionDetail] = useState<SessionDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await apiGet<{ plans: TaskPlanRow[]; enabled: boolean }>("/ai/plans");
      setRows(r.plans ?? []);
      const s = await apiGet<{ sessions: SessionRow[]; enabled: boolean }>("/ai/sessions?limit=10");
      setSessions(s.sessions ?? []);
    } catch (e) {
      setMsg({ ok: false, text: e instanceof ApiError ? e.message : "加载计划失败" });
    }
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const open = async (id: string) => {
    setRunId(id); setDetail(null); setQuestion(null); setMsg(null);
    try {
      setDetail(await apiGet<PlanData>(`/ai/runs/${id}/plan`));
      try {
        const q = await apiGet<QuestionResp>(`/ai/runs/${id}/question`);
        if (!q.answered && q.question) setQuestion(q.question);
      } catch { /* 无待回答问题 = 正常 */ }
    } catch (e) {
      setMsg({ ok: false, text: e instanceof ApiError ? e.message : "加载计划详情失败" });
    }
  };

  const decide = async (action: "approve" | "reject") => {
    if (!runId) return;
    setBusy(true);
    try {
      const d = await apiPost<PlanData>(`/ai/runs/${runId}/plan/${action}`,
        action === "reject" ? { reason: "APP 人工拒绝" } : {});
      setDetail(d);
      setMsg({ ok: true, text: action === "approve" ? `计划已批准（执行 run ${d.execute_run_id ?? "-"}）` : "计划已拒绝" });
      await load();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof ApiError ? e.message : "计划操作失败" });
    } finally { setBusy(false); }
  };

  const answer = async (text: string, optionIndex: number | null) => {
    if (!runId) return;
    setBusy(true);
    try {
      await apiPost(`/ai/runs/${runId}/answers`, { answer: text, option_index: optionIndex });
      setQuestion(null);
      setMsg({ ok: true, text: "回答已提交，run 已恢复" });
    } catch (e) {
      setMsg({ ok: false, text: e instanceof ApiError ? e.message : "回答失败" });
    } finally { setBusy(false); }
  };

  const openSession = async (sessionId: string) => {
    try {
      setSessionDetail(await apiGet<SessionDetail>(`/ai/sessions/${sessionId}/events`));
    } catch (e) {
      setMsg({ ok: false, text: e instanceof ApiError ? e.message : "会话加载失败" });
    }
  };

  const forkSession = async () => {
    if (!sessionDetail) return;
    setBusy(true);
    try {
      const r = await apiPost<{ session_id: string }>(
        `/ai/sessions/${sessionDetail.session_id}/fork`, { at_seq: sessionDetail.last_seq });
      setMsg({ ok: true, text: `已分支会话：${r.session_id}` });
    } catch (e) {
      setMsg({ ok: false, text: e instanceof ApiError ? e.message : "分支失败" });
    } finally { setBusy(false); }
  };

  return (
    <ScrollView contentContainerStyle={{ paddingBottom: 24 }}>
      {msg && (
        <Text style={{ fontSize: 12, marginBottom: 6, color: msg.ok ? extraColors.success : colors.destructive }}>
          {msg.text}
        </Text>
      )}
      {rows.map((p) => (
        <TouchableOpacity key={p.plan_id} onPress={() => void open(p.run_id)}
          style={{ backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8, borderWidth: 1, borderColor: runId === p.run_id ? "#c7d2fe" : extraColors.hairline }}>
          <Text style={{ fontSize: 13, fontWeight: "600", color: colors.foreground }}>{p.goal}</Text>
          <Text style={{ fontSize: 11, color: extraColors.subtle, marginTop: 2 }}>{p.status} · {p.step_count} 步 · {fmtTime(p.time)}</Text>
          {p.execute_run_id ? <Text style={{ fontSize: 11, color: extraColors.success, marginTop: 2 }}>执行 run:{p.execute_run_id}</Text> : null}
        </TouchableOpacity>
      ))}
      <AiEcosystemPanel />
      <AiSkillDraftsPanel />
      <AiManagedConfigPanel />
      {detail && (
        <PlanCard data={detail} busy={busy}
          onApprove={detail.status === "pending_approval" ? () => void decide("approve") : undefined}
          onReject={detail.status === "pending_approval" ? () => void decide("reject") : undefined} />
      )}
      {question && <QuestionCard data={question} busy={busy} onAnswer={(a, i) => void answer(a, i)} />}
      {!rows.length && <EmptyState text="暂无计划——复杂任务会先产出只读计划等你批准" />}
      <Text style={{ fontSize: 12, fontWeight: "600", color: colors.foreground, marginTop: 12 }}>历史会话</Text>
      <TextInput style={{ borderWidth: 1, borderColor: colors.secondary, borderRadius: 4, paddingHorizontal: 8, paddingVertical: 4, fontSize: 11, color: colors.foreground, marginTop: 4 }}
        placeholder="按标题/摘要搜索…" placeholderTextColor={extraColors.subtle}
        value={sessionQ} onChangeText={setSessionQ} />
      {sessions.filter((x) => !sessionQ || (x.title + x.summary).includes(sessionQ)).map((x) => (
        <TouchableOpacity key={x.session_id} onPress={() => void openSession(x.session_id)}>
          <Text style={{ fontSize: 11, color: colors.mutedForeground, marginTop: 4 }}>
            {x.title || x.session_id} · {fmtTime(x.last_message_at)}
          </Text>
        </TouchableOpacity>
      ))}
      {sessionDetail && (
        <View style={{ backgroundColor: extraColors.white, borderRadius: 8, padding: 8, marginTop: 6 }}>
          <Text style={{ fontSize: 11, color: colors.foreground }}>
            会话 {sessionDetail.session_id}：事件 {sessionDetail.event_count} 条 · 可见消息 {sessionDetail.visible_messages}
          </Text>
          {sessionDetail.summary ? (
            <Text style={{ fontSize: 10, color: extraColors.subtle, marginTop: 3 }}>
              {sessionDetail.summary.slice(0, 160)}
            </Text>
          ) : null}
          <TouchableOpacity onPress={() => void forkSession()} disabled={busy} style={{ marginTop: 4 }}>
            <Text style={{ fontSize: 11, color: "#4f46e5" }}>从此处分支</Text>
          </TouchableOpacity>
        </View>
      )}
    </ScrollView>
  );
}
