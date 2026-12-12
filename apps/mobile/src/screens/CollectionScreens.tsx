/** 采集管道三屏(P68/P69/P70,双端 1:1,服务端 /ai/collection 与 PC 共用):
 *  SourceScreen(P68 采集源管理:manual/mcp/http_import 三类,建表上限默认 5、行业包 10,仅租户管理员)、
 *  FetchLogScreen(P69 抓取日志 + 粘贴条目手动触发抓取,1-50 条)、
 *  ReviewQueueScreen(P70 复核队列:confidence 由代码计算,<0.8 入复核;采纳/拒绝 maker-checker 面)。 */

import React, { useCallback, useState } from "react";
import { Modal, ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

const fmtTime = (s: string | null) => (s ? s.slice(0, 16).replace("T", " ") : "-");
const KIND_LABEL: Record<string, string> = { manual: "手动粘贴", mcp: "MCP 连接器", http_import: "HTTP 导入", rss_import: "RSS 订阅" };
const SCOPE_LABEL: Record<string, string> = { competitor: "竞对情报", policy: "政策", tender_notice: "招标公告" };

function useErr() {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const wrap = async (fn: () => Promise<void>, fallback: string) => {
    try { await fn(); } catch (e2) { setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : fallback }); }
  };
  return { msg, setMsg, wrap };
}

/* ── P68 采集源管理 ───────────────────────────────────────────────────── */

interface SourceRow { id: string; name: string; kind: string; scope_key: string; status: number; max_sources: number | null; time: string }

export function CollectionSourcesScreen() {
  const [rows, setRows] = useState<SourceRow[]>([]);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ name: "", kind: "manual", endpoint_url: "", scope_key: "competitor" });
  const e = useErr();

  const load = useCallback(async () => {
    try { setRows(await apiGet<SourceRow[]>("/ai/collection/sources")); }
    catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "加载失败" }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const create = () => e.wrap(async () => {
    await apiPost("/ai/collection/sources", {
      name: form.name.trim(), kind: form.kind,
      endpoint_url: form.endpoint_url.trim() || undefined, scope_key: form.scope_key,
    });
    setShowNew(false); setForm({ name: "", kind: "manual", endpoint_url: "", scope_key: "competitor" });
    e.setMsg({ ok: true, text: "采集源已创建" });
    await load();
  }, "创建失败(仅租户管理员)");

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <TouchableOpacity style={S.primaryBar} onPress={() => setShowNew(true)}>
        <Text style={{ color: extraColors.white, fontSize: 13, fontWeight: "600" }}>+ 新建采集源(仅租户管理员)</Text>
      </TouchableOpacity>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {rows.map((r) => (
          <View key={r.id} style={S.card}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <Text style={S.cardTitle}>{r.name}</Text>
              <Text style={[S.badge, { backgroundColor: "#dbeafe", color: colors.accentForeground }]}>{KIND_LABEL[r.kind] ?? r.kind}</Text>
              <Text style={[S.badge, { backgroundColor: colors.secondary, color: colors.mutedForeground }]}>{SCOPE_LABEL[r.scope_key] ?? r.scope_key}</Text>
              <Text style={[S.badge, { backgroundColor: r.status === 1 ? extraColors.successBg : colors.secondary, color: r.status === 1 ? extraColors.success : colors.mutedForeground }]}>{r.status === 1 ? "启用" : "停用"}</Text>
            </View>
            <Text style={S.meta}>建表上限 {r.max_sources ?? 5} · 创建 {fmtTime(r.time)}</Text>
          </View>
        ))}
        {!rows.length && <EmptyState text="暂无采集源" />}
      </ScrollView>
      <Modal2 visible={showNew} onClose={() => setShowNew(false)} title="新建采集源">
        <TextInput style={S.input} placeholder="名称(如:幕墙行业招标公告)" value={form.name} onChangeText={(v) => setForm({ ...form, name: v })} />
        <Text style={S.meta}>类型</Text>
        <View style={S.pickerRow}>
          {(["manual", "mcp", "http_import", "rss_import"] as const).map((k) => (
            <TouchableOpacity key={k} style={[S.chip, form.kind === k && S.chipActive]} onPress={() => setForm({ ...form, kind: k })}>
              <Text style={{ fontSize: 12, color: form.kind === k ? extraColors.white : extraColors.foregroundSoft }}>{KIND_LABEL[k]}</Text>
            </TouchableOpacity>
          ))}
        </View>
        {form.kind !== "manual" && (
          <TextInput style={S.input} placeholder={form.kind === "rss_import" ? "RSS 订阅地址(http/https,出网须在 egress 白名单登记)" : "端点 URL(mcp/http_import 必填)"} autoCapitalize="none" value={form.endpoint_url} onChangeText={(v) => setForm({ ...form, endpoint_url: v })} />
        )}
        <Text style={S.meta}>入库空间</Text>
        <View style={S.pickerRow}>
          {Object.entries(SCOPE_LABEL).map(([k, label]) => (
            <TouchableOpacity key={k} style={[S.chip, form.scope_key === k && S.chipActive]} onPress={() => setForm({ ...form, scope_key: k })}>
              <Text style={{ fontSize: 12, color: form.scope_key === k ? extraColors.white : extraColors.foregroundSoft }}>{label}</Text>
            </TouchableOpacity>
          ))}
        </View>
        <Text style={S.meta}>建表上限:默认 5、行业包 10(collection_source 建表上限约束)。</Text>
        <TouchableOpacity style={[S.btn, S.btnPrimary, form.name.trim().length < 2 && { opacity: 0.5 }, { marginTop: 10 }]} onPress={create}>
          <Text style={{ color: extraColors.white }}>创建</Text>
        </TouchableOpacity>
      </Modal2>
    </View>
  );
}

/* ── P69 抓取日志 ─────────────────────────────────────────────────────── */

interface FetchLogRow { id: string; source: string; trigger: string; status: string; items_new: number; items_review: number; error: string | null; started_at: string }

export function FetchLogScreen() {
  const [rows, setRows] = useState<FetchLogRow[]>([]);
  const [sources, setSources] = useState<SourceRow[]>([]);
  const [sourceId, setSourceId] = useState("");
  const [paste, setPaste] = useState("");
  const e = useErr();

  const load = useCallback(async () => {
    try {
      const [l, s] = await Promise.all([apiGet<FetchLogRow[]>("/ai/collection/fetch-logs"), apiGet<SourceRow[]>("/ai/collection/sources")]);
      setRows(l ?? []); setSources(s ?? []);
    } catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "加载失败" }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const fetchNow = () => e.wrap(async () => {
    const src = sources.find((s) => s.id === sourceId);
    if (!src) { e.setMsg({ ok: false, text: "请先选择采集源" }); return; }
    if (src.kind === "rss_import") {  // P1-2:RSS 源直接从订阅地址拉取(无需粘贴)
      await apiPost("/ai/collection/fetch-rss", { source_id: Number(src.id), trigger: "manual" });
      e.setMsg({ ok: true, text: "RSS 拉取完成:新条目进库,低置信(confidence<0.8)自动进复核队列;注入初筛命中条目污点标记(taint=3)" });
      await load();
      return;
    }
    // 粘贴形态:每行「标题 | 内容 | URL(可选)」,1-50 条
    const items = paste.trim().split("\n").filter(Boolean).slice(0, 50).map((line) => {
      const cells = line.split("|").map((s2) => s2.trim());
      return { title: cells[0] ?? "", content: cells[1] ?? "", source_url: cells[2] || undefined };
    }).filter((i2) => i2.title);
    if (!items.length) { e.setMsg({ ok: false, text: "没有可抓取的条目(格式:标题 | 内容 | URL)" }); return; }
    await apiPost("/ai/collection/fetch", { source_id: Number(src.id), items, trigger: "manual" });
    setPaste("");
    e.setMsg({ ok: true, text: "抓取完成:新条目进库,低置信(confidence<0.8)自动进复核队列" });
    await load();
  }, "抓取失败");

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <View style={S.regBar}>
        <ScrollView horizontal style={{ flexGrow: 0, maxWidth: 150 }} showsHorizontalScrollIndicator>
          <View style={{ flexDirection: "row", gap: 6 }}>
            {sources.map((s) => (
              <TouchableOpacity key={s.id} style={[S.chip, sourceId === s.id && S.chipActive]} onPress={() => setSourceId(s.id)}>
                <Text style={{ fontSize: 10, color: sourceId === s.id ? extraColors.white : extraColors.foregroundSoft }} numberOfLines={1}>{s.name}</Text>
              </TouchableOpacity>
            ))}
          </View>
        </ScrollView>
        <TouchableOpacity style={[S.btn, S.btnPrimary]} onPress={fetchNow}><Text style={{ color: extraColors.white, fontSize: 12 }}>{sources.find((s) => s.id === sourceId)?.kind === "rss_import" ? "拉取 RSS" : "抓取"}</Text></TouchableOpacity>
      </View>
      {sources.find((s) => s.id === sourceId)?.kind !== "rss_import" && (
        <TextInput
          style={[S.input, { height: 90, textAlignVertical: "top" }]}
          placeholder={"粘贴条目(每行:标题 | 内容 | URL 可选)\n选中的采集源决定入库空间(竞对情报/政策/招标公告)"}
          value={paste} multiline onChangeText={setPaste} />
      )}
      {sources.find((s) => s.id === sourceId)?.kind === "rss_import" && (
        <Text style={[S.meta, { paddingVertical: 6 }]}>RSS 源点击「拉取 RSS」即从订阅地址抓取(每日 08:30 亦自动拉取);新源域名须在 egress 白名单登记。</Text>
      )}
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {rows.map((r) => (
          <View key={r.id} style={S.card}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <Text style={S.cardTitle}>{r.source}</Text>
              <Text style={[S.badge, { backgroundColor: r.status === "ok" ? extraColors.successBg : extraColors.dangerBg, color: r.status === "ok" ? extraColors.success : extraColors.dangerStrong }]}>{r.status}</Text>
              <Text style={S.meta}>{r.trigger}</Text>
            </View>
            <Text style={S.meta}>新增 {r.items_new} · 进复核 {r.items_review} · {fmtTime(r.started_at)}</Text>
            {r.error ? <Text style={[S.meta, { color: extraColors.dangerStrong }]}>{r.error}</Text> : null}
          </View>
        ))}
        {!rows.length && <EmptyState text="暂无抓取日志" />}
      </ScrollView>
    </View>
  );
}

/* ── P70 复核队列 ─────────────────────────────────────────────────────── */

interface ReviewRow { id: string; title: string; confidence: number | null; source_url: string | null; taint: number; source_name: string; time: string }

export function ReviewQueueScreen() {
  const [rows, setRows] = useState<ReviewRow[]>([]);
  const [reason, setReason] = useState<Record<string, string>>({});
  const e = useErr();

  const load = useCallback(async () => {
    try { setRows(await apiGet<ReviewRow[]>("/ai/collection/review-queue")); }
    catch (e2) { e.setMsg({ ok: false, text: e2 instanceof ApiError ? e2.message : "加载失败" }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const review = (item: ReviewRow, approve: boolean) => e.wrap(async () => {
    await apiPost("/ai/collection/review", { item_id: Number(item.id), approve, reason: reason[item.id] || null });
    e.setMsg({ ok: true, text: approve ? "已采纳(进库)" : "已拒绝" });
    await load();
  }, "复核失败");

  return (
    <View style={{ flex: 1 }}>
      {e.msg && <Text style={[S.notice, { color: e.msg.ok ? extraColors.success : colors.destructive }]}>{e.msg.text}</Text>}
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {rows.map((r) => (
          <View key={r.id} style={S.card}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <Text style={S.cardTitle}>{r.title}</Text>
              <Text style={[S.badge, { backgroundColor: (r.confidence ?? 0) < 0.5 ? extraColors.dangerBg : "#fef3c7", color: (r.confidence ?? 0) < 0.5 ? extraColors.dangerStrong : extraColors.warning }]}>
                置信 {r.confidence != null ? r.confidence.toFixed(2) : "-"}
              </Text>
              {r.taint >= 3 ? <Text style={[S.badge, { backgroundColor: extraColors.dangerBg, color: extraColors.dangerStrong }]}>注入嫌疑 {r.taint}</Text> : r.taint > 0 ? <Text style={[S.badge, { backgroundColor: "#fef3c7", color: extraColors.warning }]}>污染标记 {r.taint}</Text> : null}
            </View>
            <Text style={S.meta}>{r.source_name} · {fmtTime(r.time)}{r.source_url ? ` · ${r.source_url}` : ""}</Text>
            <TextInput style={[S.inlineInput, { marginTop: 6 }]} placeholder="拒绝理由(可选)" value={reason[r.id] ?? ""} onChangeText={(v) => setReason({ ...reason, [r.id]: v })} />
            <View style={{ flexDirection: "row", gap: 8, marginTop: 6 }}>
              <TouchableOpacity style={[S.btn, S.btnPlain]} onPress={() => review(r, false)}><Text style={{ fontSize: 12, color: extraColors.dangerStrong }}>拒绝</Text></TouchableOpacity>
              <TouchableOpacity style={[S.btn, S.btnPrimary]} onPress={() => review(r, true)}><Text style={{ fontSize: 12, color: extraColors.white }}>采纳入库</Text></TouchableOpacity>
            </View>
          </View>
        ))}
        {!rows.length && <EmptyState text="复核队列为空(confidence 低于 0.8 的条目才会进入)" />}
      </ScrollView>
    </View>
  );
}

/* 共用 Modal(本文件内) */
function Modal2({ visible, onClose, title, children }: { visible: boolean; onClose: () => void; title: string; children: React.ReactNode }) {
  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <View style={S.modalMask}>
        <View style={S.modalBox}>
          <Text style={S.modalTitle}>{title}</Text>
          {children}
          <TouchableOpacity style={[S.btn, S.btnPlain, { marginTop: 10 }]} onPress={onClose}><Text style={{ color: colors.mutedForeground }}>关闭</Text></TouchableOpacity>
        </View>
      </View>
    </Modal>
  );
}

const S = StyleSheet.create({
  notice: { fontSize: 12, padding: 10, backgroundColor: extraColors.canvas },
  primaryBar: { backgroundColor: colors.primary, margin: 12, padding: 10, borderRadius: 10, alignItems: "center" },
  regBar: { flexDirection: "row", gap: 8, alignItems: "center", padding: 10, backgroundColor: extraColors.white, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: extraColors.hairline },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  cardTitle: { fontSize: 13, fontWeight: "600", color: colors.sidebarAccent },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 2 },
  badge: { fontSize: 11, borderRadius: 4, paddingHorizontal: 6, paddingVertical: 2, overflow: "hidden" },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 10, fontSize: 13, marginTop: 8 },
  inlineInput: { backgroundColor: extraColors.surfaceAlt, borderRadius: 8, paddingVertical: 7, paddingHorizontal: 10, fontSize: 12 },
  pickerRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 4 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 10, paddingVertical: 5, maxWidth: 240 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  btn: { borderRadius: 8, paddingVertical: 7, paddingHorizontal: 12, alignItems: "center" },
  btnPlain: { backgroundColor: extraColors.surfaceAlt },
  btnPrimary: { backgroundColor: colors.primary },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 20 },
  modalBox: { backgroundColor: extraColors.white, borderRadius: 12, padding: 16 },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 10, color: colors.foreground },
});
