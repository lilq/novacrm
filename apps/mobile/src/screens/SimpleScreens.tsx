/** 线索列表（+新建）/ 客户 360（只读，客户由立项生成）/ 任务（+新建/完成） / Inbox（只读骨架）。 */

import React, { useCallback, useState } from "react";
import { View, Text, FlatList, StyleSheet, RefreshControl, TextInput, TouchableOpacity, Modal, Alert } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { apiGet, apiGetFull, apiPost, refreshSession, session, ApiError } from "../api/client";
import { isStepupChallenge } from "@nova/shared";
import { createWsSession, type WsLike } from "@nova/shared";
import { EmptyState } from "../components/ui";
import { AiBadge, AiEvidencePanel, AiUiRenderer, InvestigationData, UiComponentSpec, UndoCard } from "../components/aiui";
import { API_HOST } from "../api/host";
import { colors, extraColors } from "../theme/tokens";

const STATUS = ["待处理", "跟进中", "培育中", "已立项", "无效"];

export function LeadsScreen({ navigation }: { navigation: { navigate: (s: string, p?: object) => void } }) {
  const [leads, setLeads] = useState<{ id: number; project_name: string; status: number; stale: boolean; contact_mobile_mask: string | null }[]>([]);
  const [loading, setLoading] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try { setLeads(await apiGet("/leads?page_size=30")); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  return (
    <View style={{ flex: 1 }} testID="leads-screen">
      <FlatList
        data={leads}
        keyExtractor={(i) => String(i.id)}
        contentContainerStyle={{ padding: 16 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        renderItem={({ item }) => (
          <TouchableOpacity style={styles.row} onPress={() => navigation.navigate("LeadDetail", { id: item.id })}>
            <Text style={styles.rowTitle}>{item.stale ? "● " : ""}{item.project_name}</Text>
            <Text style={styles.meta}>{STATUS[item.status]}</Text>
          </TouchableOpacity>
        )}
      />
      <TouchableOpacity style={styles.fab} onPress={() => setShowNew(true)}>
        <Text style={{ color: extraColors.white, fontSize: 24 }}>＋</Text>
      </TouchableOpacity>
      <NewLeadModal visible={showNew} onClose={() => setShowNew(false)} onCreated={() => { setShowNew(false); load(); }} />
    </View>
  );
}

function NewLeadModal({ visible, onClose, onCreated }: { visible: boolean; onClose: () => void; onCreated: () => void }) {
  const [form, setForm] = useState({ project_name: "", contact_name: "", contact_mobile: "", tender_code: "", intent_amount: "" });
  const [busy, setBusy] = useState(false);
  const create = async () => {
    if (!form.project_name.trim()) return;
    setBusy(true);
    try {
      await apiPost("/leads", { ...form, intent_amount: form.intent_amount ? Number(form.intent_amount) : null });
      setForm({ project_name: "", contact_name: "", contact_mobile: "", tender_code: "", intent_amount: "" });
      onCreated();
    } catch (e) {
      Alert.alert("创建失败", e instanceof Error ? e.message : "");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <View style={styles.modalMask}>
        <View style={styles.modalBody}>
          <Text style={styles.modalTitle}>新建线索</Text>
          <TextInput style={styles.input} placeholder="项目名称 *" value={form.project_name} onChangeText={(v) => setForm({ ...form, project_name: v })} />
          <TextInput style={styles.input} placeholder="联系人" value={form.contact_name} onChangeText={(v) => setForm({ ...form, contact_name: v })} />
          <TextInput style={styles.input} placeholder="联系手机号（加密存储）" keyboardType="phone-pad" value={form.contact_mobile} onChangeText={(v) => setForm({ ...form, contact_mobile: v })} />
          <TextInput style={styles.input} placeholder="招标编号" value={form.tender_code} onChangeText={(v) => setForm({ ...form, tender_code: v })} />
          <TextInput style={styles.input} placeholder="意向金额（元）" keyboardType="number-pad" value={form.intent_amount} onChangeText={(v) => setForm({ ...form, intent_amount: v })} />
          <View style={{ flexDirection: "row", gap: 10 }}>
            <TouchableOpacity style={[styles.button, { flex: 1, backgroundColor: extraColors.hairline }]} onPress={onClose}>
              <Text style={{ textAlign: "center" }}>取消</Text>
            </TouchableOpacity>
            <TouchableOpacity style={[styles.button, { flex: 1 }]} onPress={create} disabled={busy || !form.project_name}>
              <Text style={styles.buttonText}>{busy ? "创建中…" : "创建"}</Text>
            </TouchableOpacity>
          </View>
        </View>
      </View>
    </Modal>
  );
}

export function Customer360Screen({ navigation }: { navigation: { navigate: (s: string, p?: object) => void } }) {
  const [customers, setCustomers] = useState<{ id: number; customer_name: string; customer_code: string; mobile_mask: string | null }[]>([]);
  const [loading, setLoading] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try { setCustomers(await apiGet("/customers?page_size=30")); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  return (
    <View style={{ flex: 1 }}>
      <FlatList
        data={customers}
        keyExtractor={(i) => String(i.id)}
        contentContainerStyle={{ padding: 16 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        renderItem={({ item }) => (
          <TouchableOpacity style={styles.row} onPress={() => navigation.navigate("CustomerDetail", { id: item.id })}>
            <View style={{ flex: 1 }}>
              <Text style={styles.rowTitle}>{item.customer_name}</Text>
              <Text style={styles.meta}>{item.customer_code}</Text>
            </View>
            <Text style={styles.meta}>{item.mobile_mask ?? ""}</Text>
          </TouchableOpacity>
        )}
      />
      <EmptyState text="客户由线索立项生成（双端 1:1 口径：不直接新增客户）" />
    </View>
  );
}

export function TasksScreen() {
  const [tasks, setTasks] = useState<{ id: number; title: string; status: number; deadline: string | null }[]>([]);
  const [loading, setLoading] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [title, setTitle] = useState("");
  const [deadline, setDeadline] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try { setTasks(await apiGet("/tasks?page_size=30")); } finally { setLoading(false); }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  const st = ["待办", "完成", "逾期"];
  const complete = async (id: number) => {
    try { await apiPost(`/tasks/${id}/complete`, {}); await load(); } catch (e) { Alert.alert("操作失败", e instanceof Error ? e.message : ""); }
  };
  const create = async () => {
    if (!title.trim()) return;
    setBusy(true);
    try {
      await apiPost("/tasks", { title: title.trim(), deadline: deadline ? new Date(deadline).toISOString() : null });
      setTitle(""); setDeadline(""); setShowNew(false); await load();
    } catch (e) { Alert.alert("创建失败", e instanceof Error ? e.message : ""); } finally { setBusy(false); }
  };
  return (
    <View style={{ flex: 1 }}>
      <FlatList
        data={tasks}
        keyExtractor={(i) => String(i.id)}
        contentContainerStyle={{ padding: 16 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        renderItem={({ item }) => (
          <View style={styles.row}>
            <View style={{ flex: 1, paddingRight: 8 }}>
              <Text style={[styles.rowTitle, item.status === 1 && { color: extraColors.subtle }]}>{item.title}</Text>
              <Text style={[styles.meta, item.status === 2 && { color: colors.destructive }]}>
                {st[item.status]} · {item.deadline?.slice(0, 10) ?? "无期限"}
              </Text>
            </View>
            {item.status !== 1 && (
              <TouchableOpacity style={styles.miniButton} onPress={() => complete(item.id)}>
                <Text style={{ color: colors.primary }}>完成</Text>
              </TouchableOpacity>
            )}
          </View>
        )}
      />
      <TouchableOpacity style={styles.fab} onPress={() => setShowNew(true)}>
        <Text style={{ color: extraColors.white, fontSize: 24 }}>＋</Text>
      </TouchableOpacity>
      <Modal visible={showNew} transparent animationType="slide" onRequestClose={() => setShowNew(false)}>
        <View style={styles.modalMask}>
          <View style={styles.modalBody}>
            <Text style={styles.modalTitle}>新建任务</Text>
            <TextInput style={styles.input} placeholder="任务标题 *" value={title} onChangeText={setTitle} />
            <TextInput style={styles.input} placeholder="期限（YYYY-MM-DD HH:MM，可空）" value={deadline} onChangeText={setDeadline} />
            <View style={{ flexDirection: "row", gap: 10 }}>
              <TouchableOpacity style={[styles.button, { flex: 1, backgroundColor: extraColors.hairline }]} onPress={() => setShowNew(false)}>
                <Text style={{ textAlign: "center" }}>取消</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.button, { flex: 1 }]} onPress={create} disabled={busy || !title}>
                <Text style={styles.buttonText}>{busy ? "创建中…" : "创建"}</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

/** Inbox（P66 + V3-P0-3）：待办 / AI 建议 / 消息三 Tab；建议可采纳、建任务、确认 Plan、撤销。 */
interface Suggestion {
  type: "derived" | "plan" | "action";
  id: string;
  obj_type?: string; obj_id?: string; title?: string; kind?: string;
  confidence?: number | null; conclusion?: string | null; reason?: string | null;
  next_step?: string | null; investigation?: InvestigationData | null; time?: string;
  ui?: UiComponentSpec | null;
  op?: string; diff?: Record<string, unknown>; status?: string;
  target_type?: string; target_id?: string;
  tool_id?: string; undo_payload?: Record<string, unknown>;
}

export function InboxScreen() {
  const [tab, setTab] = useState<"todos" | "suggestions" | "messages">("todos");
  const [stepupPlan, setStepupPlan] = useState<{ planId: string; code: string; typed: string } | null>(null); // EV8
  const [todos, setTodos] = useState<{ id: number; title: string; overdue: boolean; deadline: string | null }[]>([]);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [messages, setMessages] = useState<{ id: number; category: string; title: string; content: string | null; read: boolean; time: string }[]>([]);
  const [unread, setUnread] = useState(0);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setTodos(await apiGet("/inbox/todos"));
      try {
        const sg = await apiGetFull<{ items: Suggestion[] }>("/inbox/suggestions");
        setSuggestions(sg.data?.items ?? []);
      } catch { setSuggestions([]); } // 建议失败不阻断待办/消息
      const full = await apiGetFull<{ id: number; category: string; title: string; content: string | null; read: boolean; time: string }[]>("/inbox/messages");
      setMessages(full.data);
      setUnread(full.unread ?? 0);
    } finally {
      setLoading(false);
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  // WS 实时（TECH §7〔T13〕）：notification 帧 → 刷新未读。
  // 阶段 4.2：连接/重连/续期/去重全部走共享 WsSession（与 web 同一份实现，避免三处各写一遍）。
  React.useEffect(() => {
    const ws = createWsSession({
      tenantId: session.auth().tenantId ?? "",
      secure: false,
      host: API_HOST,
      protocols: () => session.wsProtocols(),
      connect: (url, protocols) => new WebSocket(url, protocols) as unknown as WsLike,
      readCursor: () => null, // 游标由 session 内存镜像维护（AsyncStorage 持久化在 session 内）
      writeCursor: (id) => session.noteEventId(id),
      schedule: (fn, ms) => setTimeout(fn, ms),
      cancel: (h) => clearTimeout(h as ReturnType<typeof setTimeout>),
      refresh: refreshSession,
      onFrame: (msg) => {
        if (msg.type === "notification") load();
      },
    });
    ws.start();
    return () => ws.stop();
  }, [load]);

  const markRead = async (id: number) => {
    try { await apiPost(`/inbox/messages/${id}/read`, {}); await load(); } catch { /* 已读失败静默 */ }
  };
  const readAll = async () => {
    try { await apiPost("/inbox/messages/read-all", {}); await load(); } catch { /* 静默 */ }
  };
  // V3-P0-3：建议办理（建任务 = Plan，人确认后执行；反馈走 ai_feedback）
  const suggestionTask = async (s: Suggestion) => {
    try {
      await apiPost(`/inbox/suggestions/${s.id}/task`, {
        title: s.next_step || s.conclusion || undefined,
      });
      await load();
      Alert.alert("已生成提案", "任务将在你确认后创建（Inbox 待确认卡）。");
    } catch (e) {
      Alert.alert("提交失败", e instanceof Error ? e.message : "请稍后重试");
    }
  };
  const suggestionFeedback = async (id: string, decision: "accept" | "ignore") => {
    try { await apiPost(`/inbox/suggestions/${id}/feedback`, { decision }); await load(); }
    catch (e) { Alert.alert("反馈失败", e instanceof Error ? e.message : "请稍后重试"); }
  };
  const decidePlan = async (id: string, accept: boolean, stepupCode?: string) => {
    try {
      await apiPost(`/ai/gov/plans/${id}/${accept ? "accept" : "reject"}`,
        accept ? { note: null, ...(stepupCode ? { stepup_code: stepupCode } : {}) } : {});
      setStepupPlan(null);
      await load();
    } catch (e) {
      // EV8 逐笔授权：423 STEPUP.* → 签发一次性授权码并打开确认框（后端为唯一事实源，前端不读 flag）
      if (e instanceof ApiError && accept && isStepupChallenge(e.code)) {
        try {
          const grant = await apiPost<{ code: string }>(`/ai/gov/plans/${id}/authorize-challenge`, {});
          setStepupPlan({ planId: id, code: String(grant?.code ?? ""), typed: "" });
        } catch { Alert.alert("授权失败", "授权码签发失败，请稍后重试"); }
        return;
      }
      Alert.alert("操作失败", e instanceof Error ? e.message : "请稍后重试");
    }
  };
  const ICON: Record<string, string> = { task_assigned: "📋", task_completed: "✅", pool_recalled: "🌊", pool_claimed: "🤝", system: "📣" };

  return (
    <View style={{ flex: 1 }} testID="inbox-screen">
      <View style={styles.tabs}>
        <TouchableOpacity style={[styles.tab, tab === "todos" && styles.tabOn]} onPress={() => setTab("todos")}>
          <Text style={[styles.tabText, tab === "todos" && styles.tabTextOn]}>待办（{todos.length}）</Text>
        </TouchableOpacity>
        <TouchableOpacity style={[styles.tab, tab === "suggestions" && styles.tabOn]} onPress={() => setTab("suggestions")}>
          <Text style={[styles.tabText, tab === "suggestions" && styles.tabTextOn]}>AI 建议（{suggestions.length}）</Text>
        </TouchableOpacity>
        <TouchableOpacity style={[styles.tab, tab === "messages" && styles.tabOn]} onPress={() => setTab("messages")}>
          <Text style={[styles.tabText, tab === "messages" && styles.tabTextOn]}>消息{unread > 0 ? `（${unread}）` : ""}</Text>
        </TouchableOpacity>
      </View>
      {tab === "todos" ? (
        <FlatList
          data={todos}
          keyExtractor={(i) => String(i.id)}
          contentContainerStyle={{ padding: 16 }}
          refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
          renderItem={({ item }) => (
            <View style={styles.row}>
              <Text style={styles.rowTitle}>{item.overdue ? "⚠ " : ""}{item.title}</Text>
              <Text style={styles.meta}>{item.deadline?.slice(0, 10) ?? "无期限"}</Text>
            </View>
          )}
          ListEmptyComponent={<EmptyState text="🎉 没有待办" />}
        />
      ) : tab === "suggestions" ? (
        <FlatList
          data={suggestions}
          keyExtractor={(i) => `${i.type}-${i.id}`}
          contentContainerStyle={{ padding: 16 }}
          refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
          renderItem={({ item }) => (
            <View style={styles.suggCard}>
              {item.type === "derived" && (
                <>
                  <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
                    <AiBadge />
                    <Text style={styles.rowTitle}>{item.title || item.obj_type}</Text>
                  </View>
                  <View style={{ marginTop: 6 }}>
                    <AiUiRenderer components={item.ui ? [item.ui] : []} />
                  </View>
                  {item.reason ? <Text style={styles.meta}>理由：{item.reason}</Text> : null}
                  <AiEvidencePanel investigation={item.investigation} />
                  <View style={{ flexDirection: "row", gap: 8, marginTop: 8, flexWrap: "wrap" }}>
                    <TouchableOpacity style={styles.miniButton} onPress={() => suggestionTask(item)}>
                      <Text style={{ color: colors.primary, fontSize: 12 }}>采纳并建任务</Text>
                    </TouchableOpacity>
                    <TouchableOpacity style={styles.miniButton} onPress={() => suggestionFeedback(item.id, "accept")}>
                      <Text style={{ color: colors.primary, fontSize: 12 }}>采纳</Text>
                    </TouchableOpacity>
                    <TouchableOpacity style={styles.miniButton} onPress={() => suggestionFeedback(item.id, "ignore")}>
                      <Text style={{ color: colors.mutedForeground, fontSize: 12 }}>忽略</Text>
                    </TouchableOpacity>
                  </View>
                </>
              )}
              {item.type === "plan" && (
                <>
                  <Text style={styles.rowTitle}>待确认：{item.op}</Text>
                  {item.reason ? <Text style={styles.meta}>理由：{item.reason}</Text> : null}
                  <Text style={styles.meta} numberOfLines={3}>{JSON.stringify(item.diff ?? {})}</Text>
                  <View style={{ flexDirection: "row", gap: 8, marginTop: 8 }}>
                    <TouchableOpacity style={styles.miniButton} onPress={() => decidePlan(item.id, true)}>
                      <Text style={{ color: colors.primary, fontSize: 12 }}>确认执行</Text>
                    </TouchableOpacity>
                    <TouchableOpacity style={styles.miniButton} onPress={() => decidePlan(item.id, false)}>
                      <Text style={{ color: colors.mutedForeground, fontSize: 12 }}>拒绝</Text>
                    </TouchableOpacity>
                  </View>
                </>
              )}
              {item.type === "action" && (
                <UndoCard actionId={item.id} title={item.tool_id || "AI 自动动作"}
                  detail={JSON.stringify(item.undo_payload ?? {}).slice(0, 120)} />
              )}
            </View>
          )}
          ListEmptyComponent={<EmptyState text="今天没有需要 AI 帮你判断的事" />}
        />
      ) : (
        <View style={{ flex: 1 }}>
          {unread > 0 && (
            <TouchableOpacity style={styles.readAllButton} onPress={readAll}>
              <Text style={{ color: colors.primary, fontSize: 13 }}>全部已读</Text>
            </TouchableOpacity>
          )}
          <FlatList
            data={messages}
            keyExtractor={(i) => String(i.id)}
            contentContainerStyle={{ padding: 16 }}
            refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
            renderItem={({ item }) => (
              <TouchableOpacity
                style={[styles.row, !item.read && styles.rowUnread]}
                onPress={() => !item.read && markRead(item.id)}
              >
                <Text style={{ fontSize: 16, marginRight: 8 }}>{ICON[item.category] ?? "📣"}</Text>
                <View style={{ flex: 1 }}>
                  <Text style={[styles.rowTitle, item.read && { color: colors.mutedForeground }]}>{item.title}</Text>
                  {item.content ? <Text style={styles.meta}>{item.content}</Text> : null}
                  <Text style={[styles.meta, { color: colors.border }]}>{item.time?.slice(0, 16).replace("T", " ")}</Text>
                </View>
                {!item.read && <View style={styles.unreadDot} />}
              </TouchableOpacity>
            )}
            ListEmptyComponent={<EmptyState text="暂无消息" />}
          />
        </View>
      )}
      {/* EV8 逐笔授权确认（一次性码，绑定当前 Plan；后端 423 驱动，前端不读 flag） */}
      <Modal visible={stepupPlan !== null} transparent animationType="fade" onRequestClose={() => setStepupPlan(null)}>
        <View style={{ flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", padding: 24 }}>
          <View style={{ backgroundColor: extraColors.white, borderRadius: 12, padding: 16 }}>
            <Text style={{ fontSize: 16, fontWeight: "600", marginBottom: 8 }}>逐笔授权确认</Text>
            <Text style={{ fontSize: 12, color: "#6b7280", marginBottom: 8 }}>
              该操作需要逐笔授权。授权码绑定当前待办，一次性有效（10 分钟内），请抄写完成确认。
            </Text>
            <View style={{ backgroundColor: "#f3f4f6", borderRadius: 8, padding: 12, marginBottom: 8 }}>
              <Text style={{ fontSize: 20, letterSpacing: 6, textAlign: "center", fontWeight: "600" }}>{stepupPlan?.code}</Text>
            </View>
            <TextInput
              style={{ borderWidth: 1, borderColor: "#d1d5db", borderRadius: 8, padding: 10, marginBottom: 12 }}
              placeholder="输入上方授权码"
              value={stepupPlan?.typed ?? ""}
              onChangeText={(v) => setStepupPlan((s0) => (s0 ? { ...s0, typed: v } : s0))}
              autoCapitalize="characters"
            />
            <View style={{ flexDirection: "row", justifyContent: "flex-end", gap: 8 }}>
              <TouchableOpacity style={{ paddingVertical: 8, paddingHorizontal: 14, borderRadius: 8, borderWidth: 1, borderColor: "#d1d5db" }}
                onPress={() => setStepupPlan(null)}>
                <Text>取消</Text>
              </TouchableOpacity>
              <TouchableOpacity style={{ paddingVertical: 8, paddingHorizontal: 14, borderRadius: 8, backgroundColor: "#16a34a" }}
                onPress={async () => {
                  if (!stepupPlan?.typed.trim()) return;
                  const s0 = stepupPlan;
                  setStepupPlan(null);
                  await decidePlan(s0.planId, true, s0.typed.trim());
                }}>
                <Text style={{ color: extraColors.white }}>确认并提交</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 8, flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  suggCard: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 8 },
  rowUnread: { backgroundColor: "#eff6ff" },
  unreadDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: colors.primary },
  readAllButton: { alignItems: "flex-end", paddingHorizontal: 16, paddingTop: 12 },
  tabs: { flexDirection: "row", padding: 12, gap: 8 },
  tab: { flex: 1, borderWidth: 1, borderColor: colors.border, borderRadius: 10, padding: 8, alignItems: "center" },
  tabOn: { backgroundColor: colors.primary, borderColor: colors.primary },
  tabText: { fontSize: 13, color: extraColors.foregroundSoft },
  tabTextOn: { color: extraColors.white, fontWeight: "600" },
  rowTitle: { fontSize: 14, flexShrink: 1, marginRight: 8 },
  meta: { fontSize: 12, color: colors.mutedForeground },
  fab: { position: "absolute", right: 20, bottom: 24, width: 52, height: 52, borderRadius: 26, backgroundColor: colors.primary, alignItems: "center", justifyContent: "center", elevation: 4 },
  miniButton: { borderWidth: 1, borderColor: colors.primary, borderRadius: 8, paddingHorizontal: 10, paddingVertical: 4 },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 24 },
  modalBody: { backgroundColor: extraColors.white, borderRadius: 14, padding: 20 },
  modalTitle: { fontSize: 16, fontWeight: "600", marginBottom: 12 },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 12, marginBottom: 10, fontSize: 14 },
  button: { backgroundColor: colors.primary, borderRadius: 10, padding: 13, alignItems: "center" },
  buttonText: { color: extraColors.white, fontWeight: "600" },
});
