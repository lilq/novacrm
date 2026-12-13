/** CC14/CC15/CC17/CC19 运维面板（移动端）：
 * - 端点运营：供应商预设 / 路由预览 / YAML 导出 / 测速 / 配置快照（只读 + 无 step-up 动作）；
 * - 技能草案：列表 → 批准/拒绝 → 导出 PR 工件（与 PC 治理台同接口）；
 * - 托管配置：active 与版本可见；发布/回滚需 PC 端 MFA step-up + 第二确认人；
 * - MCP per-agent 授权：按 server 绑定 agent 与 scopes（缺失即拒绝）。
 */
import React, { useCallback, useEffect, useState } from "react";
import { ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { api, ApiError, apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

/* ── CC15 端点运营 ───────────────────────────────────────────────────── */

interface Preset { preset: string; name: string; provider: string; serving: string; ctx_window: number }
interface Preview {
  chosen: string;
  candidates: { endpoint_id: string; serving?: string; ctx_window?: number; data_class_max?: number }[];
}

export function AiEndpointOpsPanel() {
  const [presets, setPresets] = useState<Preset[]>([]);
  const [endpointId, setEndpointId] = useState("");
  const [routeKey, setRouteKey] = useState("chat.assistant");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [yaml, setYaml] = useState<string | null>(null);
  const [speed, setSpeed] = useState<Record<string, unknown> | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const r = await apiGet<{ presets: Preset[] }>("/ai/gov/endpoint-presets");
        setPresets(r.presets ?? []);
      } catch { setPresets([]); }
    })();
  }, []);

  const run = async (fn: () => Promise<string>) => {
    setBusy(true);
    try { setMsg(await fn()); } catch (e) { setMsg(e instanceof ApiError ? e.message : "操作失败"); }
    finally { setBusy(false); }
  };

  return (
    <View style={P.card}>
      <Text style={P.title}>端点运营（CC15）</Text>
      {msg ? <Text style={P.msg}>{msg}</Text> : null}
      <View style={P.row}>
        <TextInput style={[P.input, { flex: 1 }]} placeholder="endpoint_id" placeholderTextColor={extraColors.subtle}
          value={endpointId} onChangeText={setEndpointId} autoCapitalize="none" />
        <TouchableOpacity style={P.btn} disabled={busy || !endpointId.trim()}
          onPress={() => void run(async () => {
            const r = await apiPost<Record<string, unknown>>(`/ai/gov/endpoints/${endpointId.trim()}/speed-test`, {});
            setSpeed(r);
            return "测速完成（仅运营参考，不改路由）";
          })}><Text style={P.btnText}>测速</Text></TouchableOpacity>
      </View>
      {speed ? <Text style={P.pre}>{JSON.stringify(speed, null, 2)}</Text> : null}
      <View style={P.row}>
        <TextInput style={[P.input, { flex: 1 }]} placeholder="route_key" placeholderTextColor={extraColors.subtle}
          value={routeKey} onChangeText={setRouteKey} autoCapitalize="none" />
        <TouchableOpacity style={P.btn} disabled={busy || !routeKey.trim()}
          onPress={() => void run(async () => {
            const r = await apiGet<Preview>(`/ai/gov/route-preview/${encodeURIComponent(routeKey.trim())}`);
            setPreview(r);
            return "路由预览已更新（不改路由）";
          })}><Text style={P.btnText}>预览</Text></TouchableOpacity>
        <TouchableOpacity style={P.btn} disabled={busy}
          onPress={() => void run(async () => {
            const r = await apiGet<{ yaml: string; count: number }>("/ai/gov/endpoints/export");
            setYaml(r.yaml);
            return `已导出 ${r.count} 个端点的 YAML（不含密钥）`;
          })}><Text style={P.btnText}>导出</Text></TouchableOpacity>
      </View>
      {preview ? (
        <View style={{ marginTop: 4 }}>
          <Text style={P.meta}>首选：{preview.chosen}</Text>
          {preview.candidates.map((c, i) => (
            <Text key={c.endpoint_id} style={P.meta}>
              {i + 1}. {c.endpoint_id}{c.serving ? ` · ${c.serving}` : ""}
              {c.ctx_window ? ` · ctx ${c.ctx_window}` : ""}{c.data_class_max != null ? ` · L${c.data_class_max}` : ""}
            </Text>
          ))}
        </View>
      ) : null}
      {yaml ? <ScrollView style={{ maxHeight: 160, marginTop: 4 }}><Text style={P.pre}>{yaml}</Text></ScrollView> : null}
      <TouchableOpacity style={[P.btn, { alignSelf: "flex-start", marginTop: 6 }]} disabled={busy}
        onPress={() => void run(async () => {
          const r = await apiPost<{ version: number; etag: string }>("/ai/gov/endpoint-config/snapshot", {});
          return `已生成配置快照 v${r.version}（${r.etag}）`;
        })}><Text style={P.btnText}>生成配置快照</Text></TouchableOpacity>
      <Text style={[P.meta, { marginTop: 8 }]}>供应商预设（模板，不直接改配置）：</Text>
      <View style={P.chips}>
        {presets.map((p) => (
          <Text key={p.preset} style={P.chip}>{p.name} · {p.serving} · {p.ctx_window}</Text>
        ))}
      </View>
      {!presets.length ? <Text style={P.meta}>暂无预设（或当前账号非租户管理员）</Text> : null}
      <Text style={[P.meta, { marginTop: 6 }]}>配置回滚需 PC 端 MFA step-up + 第二确认人；App 仅展示与生成快照。</Text>
    </View>
  );
}

/* ── CC17 技能草案审核 ───────────────────────────────────────────────── */

interface DraftRow {
  draft_id: string; skill_id: string; intent: string; source_kind: string;
  trace_run_id: string | null; status: string; golden_cases: number; time: string | null;
}

export function AiSkillDraftsPanel() {
  const [rows, setRows] = useState<DraftRow[]>([]);
  const [status, setStatus] = useState("");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [payload, setPayload] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await apiGet<{ drafts: DraftRow[] }>(`/ai/skills/drafts?limit=20${status ? `&status=${status}` : ""}`);
      setRows(r.drafts ?? []);
    } catch { setRows([]); }  // 非管理员不展示
  }, [status]);
  useEffect(() => { void load(); }, [load]);

  const review = async (id: string, decision: "approve" | "reject") => {
    try {
      await apiPost(`/ai/skills/drafts/${id}/review`, { decision, note: note || null });
      setMsg(decision === "approve" ? "草案已批准（可导出 PR 工件）" : "草案已拒绝");
      await load();
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "审核失败"); }
  };
  const exportPr = async (id: string) => {
    try {
      const r = await apiGet<Record<string, unknown>>(`/ai/skills/drafts/${id}/export`);
      setPayload(JSON.stringify(r, null, 2));
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "导出失败（需先批准）"); }
  };

  return (
    <View style={P.card}>
      <Text style={P.title}>技能草案（CC17 成功轨迹沉淀）</Text>
      <View style={P.chips}>
        {[["", "全部"], ["draft", "待审核"], ["approved", "已批准"], ["rejected", "已拒绝"]].map(([k, label]) => (
          <TouchableOpacity key={k} style={[P.chip, status === k && P.chipActive]} onPress={() => setStatus(k)}>
            <Text style={[P.chipText, status === k && P.chipTextActive]}>{label}</Text>
          </TouchableOpacity>
        ))}
      </View>
      <TextInput style={P.input} placeholder="审核备注（可选）" placeholderTextColor={extraColors.subtle}
        value={note} onChangeText={setNote} />
      {rows.slice(0, 8).map((d) => (
        <View key={d.draft_id} style={P.listRow}>
          <View style={{ flex: 1 }}>
            <Text style={P.itemTitle}>{d.skill_id}</Text>
            <Text style={P.meta}>{d.status} · {d.intent} · {d.source_kind} · golden {d.golden_cases}
              {d.trace_run_id ? ` · run ${d.trace_run_id}` : ""}</Text>
          </View>
          {(d.status === "draft" || d.status === "submitted") ? (
            <>
              <TouchableOpacity style={P.btn} onPress={() => void review(d.draft_id, "approve")}><Text style={P.btnText}>批准</Text></TouchableOpacity>
              <TouchableOpacity style={P.btn} onPress={() => void review(d.draft_id, "reject")}><Text style={[P.btnText, { color: colors.destructive }]}>拒绝</Text></TouchableOpacity>
            </>
          ) : null}
          {d.status === "approved" ? (
            <TouchableOpacity style={P.btn} onPress={() => void exportPr(d.draft_id)}><Text style={P.btnText}>导出</Text></TouchableOpacity>
          ) : null}
        </View>
      ))}
      {!rows.length ? <Text style={P.meta}>暂无草案（运行记录「存为技能」生成）</Text> : null}
      {msg ? <Text style={P.msg}>{msg}</Text> : null}
      {payload ? <ScrollView style={{ maxHeight: 180, marginTop: 4 }}><Text style={P.pre}>{payload}</Text></ScrollView> : null}
    </View>
  );
}

/* ── CC19 托管配置（只读版本；发布/回滚在 PC） ──────────────────────── */

interface Version { version: number; etag: string; active: boolean; created_at: string | null }
const SCOPES: [string, string][] = [
  ["ai_flags", "AI 开关"], ["endpoint_config", "端点配置"],
  ["route_weights", "路由权重"], ["kill_switch", "止血状态"],
];

export function AiManagedConfigPanel() {
  const [scope, setScope] = useState("ai_flags");
  const [active, setActive] = useState<{ version: number; etag: string } | null>(null);
  const [versions, setVersions] = useState<Version[]>([]);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const r = await apiGet<{ active: { version: number; etag: string } | null; versions: Version[] }>(
          `/ai/gov/managed-config/${scope}`);
        setActive(r.active); setVersions(r.versions ?? []); setMsg(null);
      } catch { setActive(null); setVersions([]); setMsg("托管配置仅租户管理员可见"); }
    })();
  }, [scope]);

  return (
    <View style={P.card}>
      <Text style={P.title}>托管配置（CC19 签名快照）</Text>
      <View style={P.chips}>
        {SCOPES.map(([k, label]) => (
          <TouchableOpacity key={k} style={[P.chip, scope === k && P.chipActive]} onPress={() => setScope(k)}>
            <Text style={[P.chipText, scope === k && P.chipTextActive]}>{label}</Text>
          </TouchableOpacity>
        ))}
      </View>
      <Text style={P.meta}>active：{active ? `v${active.version} · ${active.etag}` : "无（尚未发布签名快照）"}</Text>
      {versions.slice(0, 8).map((v) => (
        <View key={v.version} style={P.listRow}>
          <Text style={P.meta}>v{v.version} · {v.etag}</Text>
          {v.active ? <Text style={[P.meta, { color: extraColors.success }]}>active</Text> : null}
          <Text style={[P.meta, { marginLeft: "auto" }]}>{v.created_at ? v.created_at.slice(0, 16).replace("T", " ") : "-"}</Text>
        </View>
      ))}
      {msg ? <Text style={P.msg}>{msg}</Text> : null}
      <Text style={[P.meta, { marginTop: 4 }]}>发布/回滚需 PC 端 step-up 与第二确认人；App 展示版本与签名状态。</Text>
    </View>
  );
}

/* ── CC14 MCP per-agent 授权 ─────────────────────────────────────────── */

interface McpSrvLike { id: number; name: string }
interface Grant { agent_id: string; scopes: string[]; active: boolean }

export function AiMcpAgentGrantsPanel({ servers }: { servers: McpSrvLike[] }) {
  const [serverId, setServerId] = useState<number | null>(servers[0]?.id ?? null);
  const [grants, setGrants] = useState<Grant[]>([]);
  const [agent, setAgent] = useState("");
  const [scopes, setScopes] = useState("tools");
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!serverId) return;
    try {
      const r = await apiGet<{ grants: Grant[] }>(`/mcp/servers/${serverId}/agent-grants`);
      setGrants(r.grants ?? []);
    } catch { setGrants([]); }
  }, [serverId]);
  useEffect(() => { void load(); }, [load]);

  if (!servers.length) return null;
  const add = async () => {
    if (!serverId || !agent.trim()) return;
    try {
      const sc = scopes.split(",").map((x) => x.trim()).filter(Boolean);
      await apiPost(`/mcp/servers/${serverId}/agent-grants`, { agent_id: agent.trim(), scopes: sc });
      setMsg(`已授权 ${agent.trim()}`);
      setAgent("");
      await load();
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "授权失败"); }
  };
  const revoke = async (a: string) => {
    if (!serverId) return;
    try {
      await api.del(`/mcp/servers/${serverId}/agent-grants/${a}`);
      setMsg(`已撤销 ${a}`);
      await load();
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "撤销失败"); }
  };

  return (
    <View style={P.card}>
      <Text style={P.title}>MCP per-agent 授权（CC14）</Text>
      <View style={P.chips}>
        {servers.map((s) => (
          <TouchableOpacity key={s.id} style={[P.chip, serverId === s.id && P.chipActive]} onPress={() => setServerId(s.id)}>
            <Text style={[P.chipText, serverId === s.id && P.chipTextActive]}>{s.name}</Text>
          </TouchableOpacity>
        ))}
      </View>
      <View style={P.row}>
        <TextInput style={[P.input, { flex: 1 }]} placeholder="agent_id" placeholderTextColor={extraColors.subtle}
          value={agent} onChangeText={setAgent} autoCapitalize="none" />
        <TextInput style={[P.input, { width: 110 }]} placeholder="scopes" placeholderTextColor={extraColors.subtle}
          value={scopes} onChangeText={setScopes} autoCapitalize="none" />
        <TouchableOpacity style={P.btn} onPress={() => void add()}><Text style={P.btnText}>授权</Text></TouchableOpacity>
      </View>
      {grants.map((g) => (
        <View key={g.agent_id} style={P.listRow}>
          <Text style={P.meta}>{g.agent_id} · {g.scopes.join("/") || "-"} · {g.active ? "生效" : "已撤销"}</Text>
          {g.active ? (
            <TouchableOpacity style={P.btn} onPress={() => void revoke(g.agent_id)}>
              <Text style={[P.btnText, { color: colors.destructive }]}>撤销</Text>
            </TouchableOpacity>
          ) : null}
        </View>
      ))}
      {!grants.length ? <Text style={P.meta}>暂无 agent 授权（缺失即拒绝调用）</Text> : null}
      {msg ? <Text style={P.msg}>{msg}</Text> : null}
    </View>
  );
}

const P = StyleSheet.create({
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginTop: 8 },
  title: { fontSize: 13, fontWeight: "600", color: colors.foreground },
  msg: { fontSize: 11, color: colors.mutedForeground, marginTop: 4 },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 2 },
  row: { flexDirection: "row", alignItems: "center", gap: 6, marginTop: 6 },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 8, paddingVertical: 6, paddingHorizontal: 8, fontSize: 11, color: colors.foreground },
  btn: { backgroundColor: extraColors.surfaceAlt, borderRadius: 6, paddingHorizontal: 8, paddingVertical: 5 },
  btnText: { fontSize: 11, color: "#4f46e5" },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 6 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 8, paddingVertical: 4 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  chipText: { fontSize: 10, color: extraColors.foregroundSoft },
  chipTextActive: { color: extraColors.white },
  listRow: { flexDirection: "row", alignItems: "center", gap: 6, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.secondary, paddingVertical: 5 },
  itemTitle: { fontSize: 12, color: colors.foreground },
  pre: { fontSize: 10, color: extraColors.foregroundSoft, fontFamily: "monospace" },
});
