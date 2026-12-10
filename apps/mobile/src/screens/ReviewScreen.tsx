/** 待审区（P38，双端 1:1）：proposed 文档审核（maker-checker：创建人不可自审，KB §12）。
 * 审核决策要有内容依据：「看内容」展开全文 chunk 序列（GET /kb/documents/{id}，审核人 scope≥2 放行）。 */

import React, { useCallback, useState } from "react";
import { View, Text, FlatList, ScrollView, StyleSheet, TouchableOpacity, RefreshControl, TextInput, Modal, Alert } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { apiGet, apiPost, ApiError } from "../api/client";
import { EmptyState, Notice } from "../components/ui";
import { colors, extraColors } from "../theme/tokens";

interface Doc {
  id: string; space_key: string; title: string; doc_type: string;
  doc_version: number; state: string; chunk_count: number; time: string;
  creator_id: string; creator_name: string;
}
interface DocDetail {
  doc_id: string; title: string; state: string; doc_version: number; creator_name: string;
  chunks: { seq: number; text: string; heading_path: string[] | null; block_kind: number }[];
}

interface Advice {
  deterministic: {
    data_class_current: number; data_class_detected: number; data_class_suggested: number;
    data_class_label: string; data_class_reasons: string[];
    sensitive: { category: string; level: number; count: number; samples: string[] }[];
    duplicates: { doc_id: string; title: string; reason: string; score: number }[];
    chunk_count: number; chars: number;
  };
  ai: { summary: string; key_points: string[]; risk_flags: string[]; ai_generated: boolean } | null;
  degraded: boolean; degraded_reason?: string | null;
}

const SPACE_LABELS: Record<string, string> = {
  corp_manual: "企业知识", bid_lib: "标书库", tech_lib: "技术库",
  competitor: "竞对情报", manual_upload: "个人上传",
};

export default function ReviewScreen() {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [rejecting, setRejecting] = useState<Doc | null>(null);
  const [note, setNote] = useState("");
  const [previewId, setPreviewId] = useState<string | null>(null);
  const [preview, setPreview] = useState<DocDetail | "loading" | null>(null);
  const [advice, setAdvice] = useState<{ doc: Doc; data: Advice | null; loading: boolean; error?: string } | null>(null);

  const loadAdvice = async (d: Doc) => {
    setAdvice({ doc: d, data: null, loading: true });
    try {
      setAdvice({ doc: d, data: await apiPost<Advice>(`/kb/documents/${d.id}/review-advice`, {}), loading: false });
    } catch (e) {
      setAdvice({ doc: d, data: null, loading: false, error: e instanceof ApiError ? e.message : "AI 建议生成失败" });
    }
  };

  const togglePreview = async (d: Doc) => {
    if (previewId === d.id) { setPreviewId(null); setPreview(null); return; }
    setPreviewId(d.id);
    setPreview("loading");
    try {
      setPreview(await apiGet<DocDetail>(`/kb/documents/${d.id}`));
    } catch {
      setPreview(null);
      Alert.alert("无法查看内容", "可能无权查看（仅创建人与审核人可见）");
    }
  };

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setDocs(await apiGet<Doc[]>("/kb/documents?state=proposed&page_size=200"));
    } catch (e) {
      Alert.alert("加载失败", e instanceof Error ? e.message : "");
    } finally {
      setLoading(false);
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const approve = async (d: Doc) => {
    setBusy(true);
    try {
      await apiPost(`/kb/documents/${d.id}/review`, { decision: "approve" });
      Alert.alert("已通过", `《${d.title}》进入检索面`);
      await load();
    } catch (e) {
      Alert.alert("审核失败", e instanceof ApiError ? e.message : "请重试");
    } finally {
      setBusy(false);
    }
  };

  const doReject = async () => {
    if (!rejecting) return;
    if (note.trim().length < 2) { Alert.alert("提示", "驳回必须附理由"); return; }
    setBusy(true);
    try {
      await apiPost(`/kb/documents/${rejecting.id}/review`, { decision: "reject", note: note.trim() });
      setRejecting(null); setNote("");
      Alert.alert("已驳回", "作者修订后将重回待审");
      await load();
    } catch (e) {
      Alert.alert("审核失败", e instanceof ApiError ? e.message : "请重试");
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={{ flex: 1 }}>
      <View style={styles.header}>
        <Text style={styles.headerTitle}>待审区（{docs.length}）</Text>
        <Text style={styles.headerHint}>竞对/制度类内容强制双人审：你审别人的，别人审你的</Text>
      </View>
      <FlatList
        data={docs}
        keyExtractor={(i) => i.id}
        contentContainerStyle={{ padding: 16 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        renderItem={({ item }) => (
          <View style={styles.row}>
            <View style={{ flex: 1, paddingRight: 8 }}>
              <Text style={styles.rowTitle}>{item.title}</Text>
              <Text style={styles.meta}>
                [{SPACE_LABELS[item.space_key] ?? item.space_key}] · v{item.doc_version} · {item.chunk_count} 块 · 创建：{item.creator_name}
              </Text>
              <Text style={styles.meta}>{item.time?.slice(0, 16).replace("T", " ")} 提交</Text>
            </View>
            <View style={{ gap: 8 }}>
              <TouchableOpacity style={[styles.btn, styles.view]} onPress={() => togglePreview(item)}>
                <Text style={[styles.btnText, { color: colors.primary }]}>{previewId === item.id ? "收起" : "看内容"}</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.btn, styles.advice]} onPress={() => loadAdvice(item)}>
                <Text style={[styles.btnText, { color: "#7e22ce" }]}>AI 建议</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.btn, styles.approve]} onPress={() => approve(item)} disabled={busy}>
                <Text style={styles.btnText}>批准</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.btn, styles.reject]} onPress={() => { setRejecting(item); setNote(""); }} disabled={busy}>
                <Text style={styles.btnText}>驳回</Text>
              </TouchableOpacity>
            </View>
          </View>
        )}
        ListEmptyComponent={<EmptyState text="没有待审文档（competitor 空间入库会到这里）" />}
      />
      {previewId && (
        <ScrollView style={styles.preview} contentContainerStyle={{ padding: 12 }}>
          {preview === "loading" && <EmptyState text="加载中…" />}
          {preview && preview !== "loading" && (preview.chunks ?? []).map((c) => (
            <View key={c.seq} style={styles.chunkCard}>
              <Text style={styles.chunkMeta}>
                #{c.seq}{c.heading_path && c.heading_path.length > 0 && ` · ${c.heading_path.join(" › ")}`}
                {c.block_kind === 2 && " · 表格"}
              </Text>
              <Text style={styles.chunkText}>{c.text}</Text>
            </View>
          ))}
        </ScrollView>
      )}

      <Modal visible={!!advice} transparent animationType="slide" onRequestClose={() => setAdvice(null)}>
        <View style={styles.modalMask}>
          <ScrollView style={styles.modalBody} contentContainerStyle={{ paddingBottom: 4 }}>
            <Text style={styles.modalTitle}>AI 审核建议《{advice?.doc.title}》</Text>
            <Text style={styles.aiHint}>仅辅助，不改变状态（maker-checker 不变）</Text>
            {advice?.loading && <EmptyState text="生成中（本地模型）…" />}
            {advice?.error ? <Text style={{ color: colors.destructive, fontSize: 12 }}>{advice.error}</Text> : null}
            {advice?.data && (
              <>
                {advice.data.degraded && (
                  <Notice tone="warning">{advice.data.degraded_reason ?? "模型不可用，仅确定性建议"}</Notice>
                )}
                {advice.data.ai && (
                  <>
                    <Text style={styles.aiSummary}>{advice.data.ai.summary}</Text>
                    {advice.data.ai.key_points.length > 0 && (
                      <Text style={styles.aiMeta}>要点：{advice.data.ai.key_points.join("；")}</Text>
                    )}
                    {advice.data.ai.risk_flags.length > 0 && (
                      <Text style={[styles.aiMeta, { color: colors.destructive }]}>风险：{advice.data.ai.risk_flags.join("；")}</Text>
                    )}
                    {advice.data.ai.ai_generated && <Text style={styles.aiHint}>摘要由 AI 生成，请以正文为准</Text>}
                  </>
                )}
                <Text style={styles.aiMeta}>
                  密级：当前 L{advice.data.deterministic.data_class_current} · 检测 L{advice.data.deterministic.data_class_detected} ·
                  建议 {advice.data.deterministic.data_class_label}
                  {advice.data.deterministic.data_class_reasons.length > 0 && `（${advice.data.deterministic.data_class_reasons.join("、")}）`}
                </Text>
                <Text style={styles.aiMeta}>
                  正文 {advice.data.deterministic.chars} 字 · {advice.data.deterministic.chunk_count} 块
                </Text>
                <Text style={[styles.aiMeta, { color: advice.data.deterministic.sensitive.length ? colors.destructive : extraColors.successSolid }]}>
                  {advice.data.deterministic.sensitive.length > 0
                    ? `疑似敏感：${advice.data.deterministic.sensitive.map((s) => `${s.category}×${s.count}`).join("、")}`
                    : "未命中敏感信息词表"}
                </Text>
                {advice.data.deterministic.duplicates.length > 0 && (
                  <Text style={[styles.aiMeta, { color: extraColors.warning }]}>
                    疑似重复：{advice.data.deterministic.duplicates.map((x) => `${x.title}（${x.reason}）`).join("；")}
                  </Text>
                )}
              </>
            )}
            <TouchableOpacity style={[styles.btn, { backgroundColor: extraColors.hairline, marginTop: 10 }]} onPress={() => setAdvice(null)}>
              <Text style={{ textAlign: "center", color: extraColors.foregroundSoft }}>关闭</Text>
            </TouchableOpacity>
          </ScrollView>
        </View>
      </Modal>

      <Modal visible={!!rejecting} transparent animationType="slide" onRequestClose={() => setRejecting(null)}>
        <View style={styles.modalMask}>
          <View style={styles.modalBody}>
            <Text style={styles.modalTitle}>驳回《{rejecting?.title}》（必须附理由）</Text>
            <TextInput
              style={[styles.input, { height: 100 }]} multiline
              placeholder="驳回理由：来源不明 / 内容失实 / 需补充…"
              value={note} onChangeText={setNote}
            />
            <View style={{ flexDirection: "row", gap: 10 }}>
              <TouchableOpacity style={[styles.btn, { flex: 1, backgroundColor: extraColors.hairline }]} onPress={() => setRejecting(null)}>
                <Text style={{ textAlign: "center", color: extraColors.foregroundSoft }}>取消</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.btn, { flex: 1, backgroundColor: colors.destructive }]} onPress={doReject} disabled={busy}>
                <Text style={styles.btnText}>确认驳回</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  header: { backgroundColor: extraColors.white, padding: 12, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: extraColors.hairline },
  headerTitle: { fontSize: 15, fontWeight: "600" },
  headerHint: { fontSize: 11, color: extraColors.subtle, marginTop: 3 },
  row: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 8, flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  rowTitle: { fontSize: 14, fontWeight: "600" },
  meta: { fontSize: 11, color: colors.mutedForeground, marginTop: 3, lineHeight: 16 },
  btn: { borderRadius: 8, paddingHorizontal: 12, paddingVertical: 8, alignItems: "center" },
  view: { borderWidth: 1, borderColor: "#93c5fd", backgroundColor: extraColors.white },
  advice: { borderWidth: 1, borderColor: "#d8b4fe", backgroundColor: extraColors.white },
  approve: { backgroundColor: extraColors.successSolid },
  reject: { backgroundColor: colors.destructive },
  btnText: { color: extraColors.white, fontSize: 12, fontWeight: "600" },
  preview: { maxHeight: 260, backgroundColor: extraColors.surfaceAlt, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: extraColors.hairline },
  chunkCard: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  chunkMeta: { fontSize: 10, color: extraColors.subtle, marginBottom: 4 },
  chunkText: { fontSize: 12, color: extraColors.foregroundSoft, lineHeight: 18 },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 24 },
  modalBody: { backgroundColor: extraColors.white, borderRadius: 14, padding: 20, maxHeight: "80%" },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 6 },
  aiHint: { fontSize: 10, color: extraColors.subtle, marginBottom: 6 },
  degraded: { fontSize: 12, color: extraColors.warning, backgroundColor: "#fffbeb", padding: 8, borderRadius: 8, marginBottom: 8 },
  aiSummary: { fontSize: 13, color: colors.foreground, lineHeight: 19, marginBottom: 6 },
  aiMeta: { fontSize: 11, color: "#4b5563", lineHeight: 17, marginBottom: 4 },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 12, marginBottom: 12, fontSize: 14 },
});
