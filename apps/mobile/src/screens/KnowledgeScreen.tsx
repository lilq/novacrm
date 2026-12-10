/** 知识库（P37，双端 1:1 移动形态）：空间 Tab + 文档列表（状态徽标）+ 行展开看内容 + 粘贴文本入库 + 失效 + 待审入口（文件上传保持 Web-only，PRD §6 复杂编辑类 APP 简化）。 */

import React, { useCallback, useState } from "react";
import { View, Text, FlatList, ScrollView, StyleSheet, RefreshControl, TextInput, TouchableOpacity, Modal, Alert } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { apiGet, apiPost, apiDelete, ApiError } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface Doc {
  id: string; space_key: string; title: string; doc_type: string;
  doc_version: number; state: string; chunk_count: number; time: string;
  creator_name?: string;
}
interface DocDetail {
  doc_id: string; title: string; state: string; doc_version: number; creator_name: string;
  chunks: { seq: number; text: string; heading_path: string[] | null; block_kind: number }[];
}

const STATE_LABEL: Record<string, string> = {
  active: "已上架", proposed: "待审核", rejected: "已驳回", invalidated: "已失效",
};
const STATE_COLOR: Record<string, string> = {
  active: extraColors.successSolid, proposed: extraColors.warning, rejected: colors.destructive, invalidated: extraColors.subtle,
};

const SPACES: [string, string][] = [
  ["corp_manual", "企业知识"],
  ["bid_lib", "标书库"],
  ["tech_lib", "技术库"],
  ["policy", "制度库"],
  ["precedent", "先例库"],
  ["competitor", "竞对情报"],
  ["manual_upload", "个人上传"],
];

export default function KnowledgeScreen({ navigation }: { navigation: { navigate: (s: string, p?: object) => void } }) {
  const [space, setSpace] = useState("corp_manual");
  const [docs, setDocs] = useState<Doc[]>([]);
  const [pending, setPending] = useState(0);
  const [loading, setLoading] = useState(false);
  const [disabled, setDisabled] = useState(false);
  const [showText, setShowText] = useState(false);
  const [form, setForm] = useState({ title: "", content: "" });
  const [busy, setBusy] = useState(false);
  const [formErr, setFormErr] = useState<string | null>(null);
  const [expandId, setExpandId] = useState<string | null>(null);
  const [expand, setExpand] = useState<DocDetail | "loading" | null>(null);

  // 行展开看内容（GET /kb/documents/{id}，服务端按当前身份再鉴权）
  const toggleExpand = async (d: Doc) => {
    if (expandId === d.id) { setExpandId(null); setExpand(null); return; }
    setExpandId(d.id);
    setExpand("loading");
    try {
      setExpand(await apiGet<DocDetail>(`/kb/documents/${d.id}`));
    } catch {
      setExpand(null);
      Alert.alert("无法查看内容", "可能无权查看（未上架内容仅创建人与审核人可见）");
    }
  };

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setDocs(await apiGet<Doc[]>(`/kb/documents?space_key=${space}&page_size=100`));
      setDisabled(false);
      try { setPending((await apiGet<Doc[]>("/kb/documents?state=proposed&page_size=200")).length); } catch { /* 待审计数失败不阻断列表 */ }
    } catch (e) {
      if (e instanceof ApiError && e.code === "KB.DISABLED") setDisabled(true);
      setDocs([]);
    } finally {
      setLoading(false);
    }
  }, [space]);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  // V3-P2-2：知识图谱重建
  const graphIndex = async (d: Doc) => {
    try {
      const r = await apiPost<{ scanned: number; edges: number }>(`/kb/documents/${d.id}/graph/index`, {});
      Alert.alert("图谱已重建", `扫描 ${r.scanned} 块，写入 ${r.edges} 条边`);
    } catch (e) { Alert.alert("图谱重建失败", e instanceof ApiError ? e.message : ""); }
  };

  const invalidate = (d: Doc) => {
    Alert.alert("失效确认", `失效《${d.title}》？失效后不可见、不可检索。`, [
      { text: "取消", style: "cancel" },
      {
        text: "失效", style: "destructive",
        onPress: async () => {
          try {
            await apiDelete(`/kb/documents/${d.id}`);
            await load();
          } catch (e) {
            Alert.alert("失效失败", e instanceof ApiError ? e.message : "仅创建人或管理员可操作");
          }
        },
      },
    ]);
  };

  const submit = async () => {
    const summaryLen = (form.content ?? "").trim().length;
    if (!form.title.trim()) { setFormErr("标题必填"); return; }
    if (summaryLen < 30) { setFormErr(`内容过短（≥30 字符，当前 ${summaryLen}）`); return; }
    setBusy(true);
    setFormErr(null);
    try {
      await apiPost("/kb/documents/text", { space_key: space, title: form.title.trim(), content: form.content.trim() });
      setShowText(false);
      setForm({ title: "", content: "" });
      await load();
    } catch (e) {
      setFormErr(e instanceof Error ? e.message : "入库失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={{ flex: 1 }}>
      <View style={styles.reviewBar}>
        <Text style={styles.reviewHint}>文件上传请在 PC 端操作（移动端粘贴入库）</Text>
        <TouchableOpacity style={styles.reviewChip} onPress={() => navigation.navigate("KbReview")}>
          <Text style={{ color: extraColors.white, fontSize: 12, fontWeight: "600" }}>🔍 待审区{pending > 0 ? `（${pending}）` : ""}</Text>
        </TouchableOpacity>
      </View>
      <View style={styles.tabs}>
        {SPACES.map(([k, v]) => (
          <TouchableOpacity key={k} style={[styles.tab, space === k && styles.tabOn]} onPress={() => setSpace(k)}>
            <Text style={[styles.tabText, space === k && styles.tabTextOn]} numberOfLines={1}>{v}</Text>
          </TouchableOpacity>
        ))}
      </View>
      {disabled ? (
        <EmptyState text="知识库未开启：请管理员在「设置」页开启知识问答（ff_rag）" />
      ) : (
        <>
          <FlatList
            data={docs}
            keyExtractor={(i) => i.id}
            contentContainerStyle={{ padding: 16 }}
            refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
            renderItem={({ item }) => (
              <View style={{ marginBottom: 8 }}>
                <View style={styles.row}>
                  <TouchableOpacity style={{ flex: 1, paddingRight: 8 }} onPress={() => toggleExpand(item)}>
                    <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
                      <Text style={styles.rowTitle}>{item.title}</Text>
                      <Text style={[styles.stateBadge, { color: STATE_COLOR[item.state] ?? colors.mutedForeground }]}>
                        {STATE_LABEL[item.state] ?? item.state}
                      </Text>
                    </View>
                    <Text style={styles.meta}>v{item.doc_version} · {item.chunk_count} 块 · {item.doc_type.toUpperCase()} · {item.time?.slice(5, 10)} · 点按{expandId === item.id ? "收起" : "看内容"}</Text>
                  </TouchableOpacity>
                  {item.state !== "invalidated" && (
                    <View style={{ gap: 4, alignItems: "flex-end" }}>
                      <TouchableOpacity style={styles.invalBtn} onPress={() => void graphIndex(item)}>
                        <Text style={{ color: "#4f46e5", fontSize: 12 }}>图谱</Text>
                      </TouchableOpacity>
                      <TouchableOpacity style={styles.invalBtn} onPress={() => invalidate(item)}>
                        <Text style={{ color: colors.destructive, fontSize: 12 }}>失效</Text>
                      </TouchableOpacity>
                    </View>
                  )}
                </View>
                {expandId === item.id && (
                  <View style={styles.expandBox}>
                    {expand === "loading" && <EmptyState text="加载中…" />}
                    {expand && expand !== "loading" && (expand.chunks ?? []).map((c) => (
                      <View key={c.seq} style={styles.chunkCard}>
                        <Text style={styles.chunkMeta}>
                          #{c.seq}{c.heading_path && c.heading_path.length > 0 && ` · ${c.heading_path.join(" › ")}`}
                          {c.block_kind === 2 && " · 表格"}
                        </Text>
                        <Text style={styles.chunkText}>{c.text}</Text>
                      </View>
                    ))}
                  </View>
                )}
              </View>
            )}
            ListEmptyComponent={<EmptyState text="该空间暂无文档（右下角 ＋ 粘贴文本入库；文件上传随批次 2）" />}
          />
          <TouchableOpacity style={styles.fab} onPress={() => { setShowText(true); setFormErr(null); }}>
            <Text style={{ color: extraColors.white, fontSize: 24 }}>＋</Text>
          </TouchableOpacity>
        </>
      )}

      <Modal visible={showText} transparent animationType="slide" onRequestClose={() => setShowText(false)}>
        <View style={styles.modalMask}>
          <View style={styles.modalBody}>
            <Text style={styles.modalTitle}>粘贴文本入库（{SPACES.find(([k]) => k === space)?.[1]}）</Text>
            <TextInput style={styles.input} placeholder="文档标题 *" value={form.title} onChangeText={(v) => setForm({ ...form, title: v })} />
            <TextInput
              style={[styles.input, { height: 140 }]} multiline
              placeholder="粘贴制度/方案/答问口径（支持 Markdown 标题与表格）…"
              value={form.content} onChangeText={(v) => setForm({ ...form, content: v })}
            />
            {formErr ? <Text style={styles.formErr}>{formErr}</Text> : null}
            <View style={{ flexDirection: "row", gap: 10 }}>
              <TouchableOpacity style={[styles.button, { flex: 1, backgroundColor: extraColors.hairline }]} onPress={() => setShowText(false)}>
                <Text style={{ textAlign: "center" }}>取消</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.button, { flex: 1 }]} onPress={submit} disabled={busy}>
                <Text style={styles.buttonText}>{busy ? "切分+嵌入中…" : "入库"}</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  reviewBar: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", paddingHorizontal: 12, paddingVertical: 8, backgroundColor: extraColors.white, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: extraColors.hairline },
  reviewHint: { fontSize: 11, color: extraColors.subtle, flex: 1, paddingRight: 8 },
  reviewChip: { backgroundColor: colors.primary, borderRadius: 8, paddingHorizontal: 10, paddingVertical: 6 },
  stateBadge: { fontSize: 10, fontWeight: "600" },
  invalBtn: { borderWidth: 1, borderColor: "#fca5a5", borderRadius: 8, paddingHorizontal: 10, paddingVertical: 6 },
  tabs: { flexDirection: "row", padding: 10, gap: 6 },
  tab: { flex: 1, borderWidth: 1, borderColor: colors.border, borderRadius: 8, paddingVertical: 7, paddingHorizontal: 4, alignItems: "center" },
  tabOn: { backgroundColor: colors.primary, borderColor: colors.primary },
  tabText: { fontSize: 11, color: extraColors.foregroundSoft },
  tabTextOn: { color: extraColors.white, fontWeight: "600" },
  row: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  expandBox: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 10, marginTop: 6 },
  chunkCard: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  chunkMeta: { fontSize: 10, color: extraColors.subtle, marginBottom: 4 },
  chunkText: { fontSize: 12, color: extraColors.foregroundSoft, lineHeight: 18 },
  rowTitle: { fontSize: 14, fontWeight: "600" },
  meta: { fontSize: 12, color: colors.mutedForeground, marginTop: 2 },
  fab: { position: "absolute", right: 20, bottom: 24, width: 52, height: 52, borderRadius: 26, backgroundColor: colors.primary, alignItems: "center", justifyContent: "center", elevation: 4 },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 24 },
  modalBody: { backgroundColor: extraColors.white, borderRadius: 14, padding: 20 },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 12 },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 12, marginBottom: 10, fontSize: 14 },
  formErr: { color: colors.destructive, fontSize: 12, backgroundColor: "#fef2f2", padding: 8, borderRadius: 8, marginBottom: 10 },
  button: { backgroundColor: colors.primary, borderRadius: 10, padding: 13, alignItems: "center" },
  buttonText: { color: extraColors.white, fontWeight: "600" },
});
