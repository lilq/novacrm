/** 我的记忆(P 面,/memory,双端 1:1):「AI 对我的了解」user.reply_style 陈述式添加 +
 *  记忆列表(状态/类型筛选 + 确认/置顶/失效/删除)。信任级/状态机与 PC 同源,服务端强制权限。 */

import { EmptyState } from "../components/ui";
import React, { useCallback, useState } from "react";
import { ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { ApiError, apiDelete, apiGet, apiPost } from "../api/client";
import { RelationEdge, RelationTimeline } from "../components/aiui";
import { colors, extraColors } from "../theme/tokens";

const MEM_KEY_LABELS: Record<string, string> = {
  "customer.preference": "业主偏好", "customer.decision_note": "决策链叙述",
  "project.commitment": "双方承诺事项", "contact.comm_pref": "联系人沟通偏好", "user.reply_style": "我的回复风格偏好",
};
const STATUS: Record<number, [string, string, string]> = {
  0: ["待确认", "#fef3c7", extraColors.warning], 1: ["生效", extraColors.successBg, extraColors.success], 2: ["已被取代", colors.secondary, colors.mutedForeground],
  3: ["已失效", colors.secondary, colors.mutedForeground], 4: ["已清除", colors.secondary, colors.mutedForeground], 5: ["已过期", colors.secondary, colors.mutedForeground],
};
const TRUST: Record<number, string> = { 0: "不可信内容", 1: "AI 推断", 2: "成员陈述", 3: "业务记录·已审派生", 4: "人工确认" };

interface MemRow {
  id: string; mem_key: string; scope_type: number; anchors: { type: string; id: string }[];
  value_text: string; trust_level: number; status: number; pinned: boolean;
  author_agent_id: string | null; recorded_at: string; use_count: number;
}
/** 键注册表（阶段 4.1 动作对齐）：web 的 `/ai/memory/keys` 与 key 级熔断在移动端此前零引用。 */
interface MemKeyRow {
  mem_key: string; scope: string | null; ttl_days: number | null; enabled: boolean;
  tripped: boolean; max_cardinality: number | null; data_class: number;
}

export function MemoryScreen() {
  const [rows, setRows] = useState<MemRow[]>([]);
  const [keys, setKeys] = useState<MemKeyRow[]>([]);
  const [text, setText] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [keyFilter, setKeyFilter] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  // V3-P1-2：记忆关系
  const [gType, setGType] = useState("customer");
  const [gId, setGId] = useState("");
  const [gEdges, setGEdges] = useState<RelationEdge[]>([]);
  const [gBusy, setGBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const qs = [
        statusFilter !== "" ? `status=${statusFilter}` : "",
        keyFilter ? `mem_key=${encodeURIComponent(keyFilter)}` : "",
      ].filter(Boolean).join("&");
      setRows(await apiGet<MemRow[]>(`/ai/memory${qs ? `?${qs}` : ""}`));
      // 键注册表需租户管理员；无权限时静默降级为空（不阻断记忆列表）
      try { setKeys((await apiGet<MemKeyRow[]>("/ai/memory/keys")) ?? []); } catch { setKeys([]); }
    } catch (e2) { setError(e2 instanceof ApiError ? e2.message : "记忆加载失败"); }
  }, [statusFilter, keyFilter]);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const toggleKey = async (k: MemKeyRow) => {
    try {
      await apiPost(`/ai/memory/keys/${encodeURIComponent(k.mem_key)}/state`,
        { tripped: !k.tripped, reason: k.tripped ? null : "APP 管理员熔断" });
      setMsg(k.tripped ? "已恢复该键（读写与抽取恢复）" : "已熔断该键（停止读写与抽取产出）");
      void load();
    } catch (e2) { setMsg(e2 instanceof ApiError ? e2.message : "操作失败"); }
  };

  const addMine = async () => {
    if (text.trim().length < 2) { setMsg("内容至少 2 个字"); return; }
    try {
      // user-scope 锚点 = 本人(user 锚点 id 为占位,服务端按当前成员解析 user-scope 归属)
      await apiPost("/ai/memory", { mem_key: "user.reply_style", value_text: text.trim(), anchors: [{ type: "user", id: "self" }] });
      setMsg("已添加(成员陈述,信任级=成员陈述)");
      setText("");
      void load();
    } catch (e2) { setMsg(e2 instanceof ApiError ? e2.message : "添加失败"); }
  };
  const confirmPending = async () => {
    const targets = rows.filter((r) => r.status === 0);
    if (!targets.length) return;
    let ok = 0;
    for (const r of targets) {
      try { await apiPost(`/ai/memory/${r.id}/confirm`, {}); ok += 1; } catch { /* 单条失败不阻断批量 */ }
    }
    setMsg(`已确认 ${ok}/${targets.length} 条待审记忆`);
    void load();
  };
  const act = async (row: MemRow, action: "confirm" | "pin" | "invalidate" | "forget") => {
    try {
      if (action === "confirm") await apiPost(`/ai/memory/${row.id}/confirm`, {});
      else if (action === "pin") await apiPost(`/ai/memory/${row.id}/pin`, { pinned: !row.pinned });
      else if (action === "invalidate") await apiPost(`/ai/memory/${row.id}/invalidate`, {});
      else await apiDelete(`/ai/memory/${row.id}`);
      setMsg(action === "confirm" ? "已确认生效" : action === "pin" ? (row.pinned ? "已取消置顶" : "已置顶") : action === "invalidate" ? "已标记失效" : "已删除(正文清除,留墓碑)");
      void load();
    } catch (e2) { setMsg(e2 instanceof ApiError ? e2.message : "操作失败"); }
  };

  const loadGraph = async () => {
    if (!gId.trim()) return;
    setGBusy(true);
    try {
      const r = await apiGet<{ items: RelationEdge[] }>(
        `/ai/memory/graph?anchor_type=${gType}&anchor_id=${encodeURIComponent(gId.trim())}`);
      setGEdges(r.items ?? []);
    } catch { setGEdges([]); } finally { setGBusy(false); }
  };
  const extractGraph = async () => {
    if (!gId.trim()) return;
    setGBusy(true);
    try {
      await apiPost("/ai/memory/graph/extract", { anchor: { type: gType, id: gId.trim() } });
      await loadGraph();
    } catch (e2) { setMsg(e2 instanceof ApiError ? e2.message : "关系抽取失败"); }
    finally { setGBusy(false); }
  };

  const mine = rows.filter((r) => r.scope_type === 4 && (r.status === 0 || r.status === 1));
  return (
    <View style={{ flex: 1 }}>
      {msg && <Text style={St.notice}>{msg}</Text>}
      {error && <Text style={[St.notice, { color: colors.destructive, backgroundColor: "#fef2f2" }]}>{error}</Text>}
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        <View style={St.card}>
          <Text style={St.cardTitle}>AI 对我的了解(回复风格偏好)</Text>
          {mine.map((r) => (
            <Text key={r.id} style={St.meta}>{r.value_text}{r.status === 0 ? "(待确认)" : ""}</Text>
          ))}
          {!mine.length && <Text style={St.meta}>还没有——写一条你的沟通偏好,AI 会按它回复你。</Text>}
          <View style={{ flexDirection: "row", gap: 6, marginTop: 8 }}>
            <TextInput style={[St.inlineInput, { flex: 1 }]} placeholder="例:回复我用要点列表,别客套" value={text} onChangeText={setText} />
            <TouchableOpacity style={[St.btn, St.btnPrimary]} onPress={addMine}><Text style={{ color: extraColors.white, fontSize: 12 }}>添加</Text></TouchableOpacity>
          </View>
        </View>
        <View style={St.card}>
          <Text style={St.cardTitle}>记忆关系</Text>
          <View style={{ flexDirection: "row", gap: 6, marginTop: 6 }}>
            {(["customer", "project", "contact"] as const).map((t) => (
              <TouchableOpacity key={t} style={[St.chip, gType === t && St.chipActive]} onPress={() => setGType(t)}>
                <Text style={{ fontSize: 11, color: gType === t ? extraColors.white : extraColors.foregroundSoft }}>
                  {t === "customer" ? "客户" : t === "project" ? "项目" : "联系人"}
                </Text>
              </TouchableOpacity>
            ))}
          </View>
          <View style={{ flexDirection: "row", gap: 6, marginTop: 6 }}>
            <TextInput style={[St.inlineInput, { flex: 1 }]} placeholder="对象 ID" value={gId} onChangeText={setGId} />
            <TouchableOpacity style={[St.btn, St.btnPrimary]} disabled={gBusy} onPress={loadGraph}>
              <Text style={{ color: extraColors.white, fontSize: 12 }}>查看</Text>
            </TouchableOpacity>
            <TouchableOpacity style={[St.btn, St.btnPlain]} disabled={gBusy} onPress={extractGraph}>
              <Text style={{ color: extraColors.foregroundSoft, fontSize: 12 }}>抽取</Text>
            </TouchableOpacity>
          </View>
          <RelationTimeline edges={gEdges} />
        </View>
        <View style={St.card}>
          <Text style={St.cardTitle}>记忆键注册表（熔断后停止读写与抽取）</Text>
          {keys.map((k) => (
            <View key={k.mem_key} style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 8 }}>
              <View style={{ flex: 1 }}>
                <Text style={St.meta}>{k.mem_key}</Text>
                <Text style={St.meta}>
                  {k.scope ?? "-"} · TTL {k.ttl_days ?? "-"} 天 · 密级 L{k.data_class} · {k.enabled ? "启用" : "已停用"}
                  {k.tripped ? " · 已熔断" : ""}
                </Text>
              </View>
              <TouchableOpacity style={[St.btn, k.tripped ? St.btnPrimary : St.btnPlain]} onPress={() => toggleKey(k)}>
                <Text style={{ fontSize: 12, color: k.tripped ? extraColors.white : extraColors.foregroundSoft }}>
                  {k.tripped ? "恢复" : "熔断"}
                </Text>
              </TouchableOpacity>
            </View>
          ))}
          {!keys.length && <Text style={St.meta}>暂无键（需租户管理员权限）</Text>}
        </View>
        <View style={St.pickerRow}>
          {Object.entries(MEM_KEY_LABELS).map(([k, label]) => (
            <TouchableOpacity key={k} style={[St.chip, keyFilter === k && St.chipActive]} onPress={() => setKeyFilter(keyFilter === k ? "" : k)}>
              <Text style={{ fontSize: 11, color: keyFilter === k ? extraColors.white : extraColors.foregroundSoft }}>{label}</Text>
            </TouchableOpacity>
          ))}
          <TouchableOpacity style={[St.chip, statusFilter === "0" && St.chipActive]} onPress={() => setStatusFilter(statusFilter === "0" ? "" : "0")}>
            <Text style={{ fontSize: 11, color: statusFilter === "0" ? extraColors.white : extraColors.foregroundSoft }}>只看待确认</Text>
          </TouchableOpacity>
          {rows.some((r) => r.status === 0) && (
            <TouchableOpacity style={[St.chip, St.chipActive]} onPress={() => void confirmPending()}>
              <Text style={{ fontSize: 11, color: extraColors.white }}>
                批量确认待审（{rows.filter((r) => r.status === 0).length}）
              </Text>
            </TouchableOpacity>
          )}
        </View>
        {rows.map((r) => {
          const st = STATUS[r.status] ?? ["未知", colors.secondary, colors.mutedForeground];
          return (
            <View key={r.id} style={St.card}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <Text style={St.cardTitle}>{MEM_KEY_LABELS[r.mem_key] ?? r.mem_key}</Text>
                {r.pinned && <Text style={[St.badge, { backgroundColor: "#dbeafe", color: colors.accentForeground }]}>置顶</Text>}
                <Text style={[St.badge, { backgroundColor: st[1], color: st[2] }]}>{st[0]}</Text>
                <Text style={[St.badge, { backgroundColor: colors.secondary, color: colors.mutedForeground }]}>{TRUST[r.trust_level] ?? r.trust_level}</Text>
              </View>
              <Text style={{ fontSize: 13, color: extraColors.foregroundSoft, marginTop: 4, lineHeight: 19 }}>{r.value_text}</Text>
              <Text style={St.meta}>{r.author_agent_id === "member" || r.trust_level === 2 ? "成员添加" : "AI 抽取"} · {r.recorded_at.slice(0, 16).replace("T", " ")} · 被使用 {r.use_count} 次</Text>
              {(r.status === 0 || r.status === 1) && (
                <View style={{ flexDirection: "row", gap: 8, marginTop: 6, flexWrap: "wrap" }}>
                  {r.status === 0 && (
                    <TouchableOpacity style={[St.btn, St.btnPrimary]} onPress={() => act(r, "confirm")}><Text style={{ fontSize: 12, color: extraColors.white }}>确认生效</Text></TouchableOpacity>
                  )}
                  <TouchableOpacity style={[St.btn, St.btnPlain]} onPress={() => act(r, "pin")}><Text style={{ fontSize: 12, color: extraColors.foregroundSoft }}>{r.pinned ? "取消置顶" : "置顶"}</Text></TouchableOpacity>
                  {r.status === 1 && (
                    <TouchableOpacity style={[St.btn, St.btnPlain]} onPress={() => act(r, "invalidate")}><Text style={{ fontSize: 12, color: "#c2410c" }}>标记失效</Text></TouchableOpacity>
                  )}
                  <TouchableOpacity style={[St.btn, St.btnPlain]} onPress={() => act(r, "forget")}><Text style={{ fontSize: 12, color: extraColors.dangerStrong }}>删除</Text></TouchableOpacity>
                </View>
              )}
            </View>
          );
        })}
        {!rows.length && !error && <EmptyState text="暂无记忆" />}
      </ScrollView>
    </View>
  );
}

const St = StyleSheet.create({
  notice: { fontSize: 12, padding: 10, backgroundColor: extraColors.canvas, color: extraColors.foregroundSoft },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  cardTitle: { fontSize: 13, fontWeight: "600", color: colors.sidebarAccent },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 2 },
  badge: { fontSize: 11, borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 10, fontSize: 13, marginTop: 8 },
  inlineInput: { backgroundColor: extraColors.surfaceAlt, borderRadius: 8, paddingVertical: 7, paddingHorizontal: 10, fontSize: 12 },
  pickerRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginBottom: 10 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 10, paddingVertical: 5 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  btn: { borderRadius: 8, paddingVertical: 7, paddingHorizontal: 12, alignItems: "center" },
  btnPlain: { backgroundColor: extraColors.surfaceAlt },
  btnPrimary: { backgroundColor: colors.primary },
});
