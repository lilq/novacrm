/** AI 经营周报（移动端完整操作；AI_INSIGHT_GOVERNANCE_DESIGN §4.1）。
 * 与 PC 同一组 API：生成/查看/逐项复核/提交/批准/发布/重生成。
 * 营销人员在外跑业务时可用手机完成全流程；PC 只作为同等能力的另一入口。
 */
import React, { useCallback, useState } from "react";
import { ScrollView, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { ApiError, apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface AiReportMeta {
  report_id: string; title: string; period_start: string; period_end: string;
  status: string; current_revision: number | null; degraded: boolean | null;
  degraded_reason: string | null; generated_by: string | null;
}
interface AiReportDetail extends AiReportMeta { content_md: string; review_batch_id?: string }
interface ReviewItem {
  item_key: string; item_type: string; summary: string; decision: string;
  risk: string | null; score: number | null;
}
interface ReviewBatch { batch_id: string; status: string; total: number; items: ReviewItem[] }
interface PublishAttempt { channel: string; status: string; attempt_no: number; error: string | null }
interface Revision { revision: number; content_sha: string; generated_by: string | null; degraded: boolean; time: string | null }
interface PublishResult { channel: string; status: string; preview?: string; error?: string }
interface Me { roles: string[]; data_scope: number }

const STATUS_LABEL: Record<string, string> = {
  draft: "草稿", in_review: "待复核", approved: "已批准", published: "已发布",
  archived: "已归档", superseded: "已被替代", discarded: "已废弃",
};
const DECISION_LABEL: Record<string, string> = {
  pending: "待决", approve: "通过", reject: "拒绝", edit: "修改后通过",
};

export function AiReportsPanel() {
  const [reports, setReports] = useState<AiReportMeta[]>([]);
  const [detail, setDetail] = useState<AiReportDetail | null>(null);
  const [batch, setBatch] = useState<ReviewBatch | null>(null);
  const [attempts, setAttempts] = useState<PublishAttempt[]>([]);
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [channels, setChannels] = useState<string[]>(["inbox"]);
  const [preview, setPreview] = useState<string | null>(null);
  const [canManage, setCanManage] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const loadBatch = useCallback(async (batchId?: string) => {
    if (!batchId) { setBatch(null); return; }
    try { setBatch(await apiGet<ReviewBatch>(`/reviews/batches/${batchId}`)); }
    catch { setBatch(null); }
  }, []);

  const load = useCallback(async (id?: string) => {
    setError(null);
    setPreview(null);
    setBusy("load");
    try {
      const [list, me] = await Promise.all([
        apiGet<AiReportMeta[]>("/insight-reports"),
        apiGet<Me>("/auth/me").catch(() => null),
      ]);
      setReports(list ?? []);
      setCanManage(!!me && (me.data_scope === 3 || me.roles.includes("tenant_admin")));
      const target = id ?? list?.[0]?.report_id;
      if (!target) { setDetail(null); setBatch(null); setAttempts([]); return; }
      const d = await apiGet<AiReportDetail>(`/insight-reports/${target}`);
      setDetail(d);
      await loadBatch(d.review_batch_id);
      try { setAttempts(await apiGet<PublishAttempt[]>(`/insight-reports/${target}/publish-attempts`)); }
      catch { setAttempts([]); }
      try { setRevisions(await apiGet<Revision[]>(`/insight-reports/${target}/revisions`)); }
      catch { setRevisions([]); }
    } catch (e2) {
      setError(e2 instanceof ApiError ? e2.message : "AI 周报加载失败");
    } finally {
      setBusy(null);
    }
  }, [loadBatch]);

  useFocusEffect(useCallback(() => { load(); }, [load]));

  const run = async (label: string, fn: () => Promise<void>) => {
    setBusy(label); setMsg(null); setError(null);
    try { await fn(); }
    catch (e2) {
      const text = e2 instanceof ApiError ? e2.message : (e2 instanceof Error ? e2.message : `${label}失败`);
      setError(text);
    }
    finally { setBusy(null); }
  };

  const generate = () => run("生成", async () => {
    const r = await apiPost<{ report_id: string; workspace?: { run_id?: string } }>(
      "/insight-reports/weekly/generate", { period: "last_week" });
    setMsg(r?.workspace?.run_id
      ? `已生成本周报告（待复核）；草稿已写入工作区 run ${r.workspace.run_id}`
      : "已生成本周报告（待复核）");
    await load(r?.report_id);
  });
  const approve = (id: string) => run("批准", async () => {
    await apiPost(`/insight-reports/${id}/approve`, {});
    setMsg("报告已批准");
    await load(id);
  });
  const publish = (id: string) => run("发布", async () => {
    if (!channels.length) throw new Error("至少选择一个发布渠道");
    const r = await apiPost<{ published_artifact?: { storage_key?: string } }>(
      `/insight-reports/${id}/publish`, { channels });
    setMsg(r?.published_artifact
      ? `已发布到 ${channels.join(" / ")}；工作区草稿已提升为正式工件`
      : `已发布到 ${channels.join(" / ")}`);
    await load(id);
  });
  const previewPublish = (id: string) => run("预览", async () => {
    if (!channels.length) throw new Error("至少选择一个发布渠道");
    const r = await apiPost<{ attempts: PublishResult[] }>(`/insight-reports/${id}/publish`, { channels, dry_run: true });
    setPreview(r?.attempts?.map((a) => `[${a.channel}] ${a.preview ?? ""}`).join("\n\n") || "无预览内容");
  });
  const reject = (id: string) => run("退回", async () => {
    await apiPost(`/insight-reports/${id}/reject`, { reason: "移动端退回" });
    setMsg("报告已退回草稿");
    await load(id);
  });
  const regenerate = (id: string) => run("重生成", async () => {
    await apiPost(`/insight-reports/${id}/regenerate`, {});
    setMsg("已重生成新版本");
    await load(id);
  });
  const decide = (itemKey: string, decision: string) => run("复核", async () => {
    if (!batch) return;
    await apiPost(`/reviews/batches/${batch.batch_id}/decide`, {
      items: [{ item_key: itemKey, decision }],
    });
    await loadBatch(batch.batch_id);
    await load(detail?.report_id);
  });
  const commit = () => run("提交", async () => {
    if (!batch) return;
    await apiPost(`/reviews/batches/${batch.batch_id}/commit`, {});
    setMsg("已提交复核项");
    await load(detail?.report_id);
  });
  const toggleChannel = (ch: string) => setChannels((prev) =>
    prev.includes(ch) ? prev.filter((x) => x !== ch) : [...prev, ch]);

  if (error && !reports.length) return <EmptyState text={`${error}（需租户管理员开启 ff_report_artifact）`} />;

  const pending = batch?.items.filter((i) => i.decision === "pending").length ?? 0;
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
      {!!msg && <Text style={S.ok}>{msg}</Text>}
      {!!error && <Text style={S.err}>{error}</Text>}
      <View style={S.actionRow}>
        {canManage && (
          <TouchableOpacity style={[S.btn, busy === "生成" && S.btnDisabled]} disabled={busy === "生成"} onPress={generate}>
            <Text style={S.btnText}>{busy === "生成" ? "生成中…" : "生成本周报告"}</Text>
          </TouchableOpacity>
        )}
        <TouchableOpacity style={[S.btnGhost]} onPress={() => load(detail?.report_id)}>
          <Text style={S.btnGhostText}>{busy === "load" ? "刷新中…" : "刷新"}</Text>
        </TouchableOpacity>
      </View>
      <View style={S.chipRow}>
        {reports.map((r) => (
          <TouchableOpacity key={r.report_id} style={[S.chip, detail?.report_id === r.report_id && S.chipActive]}
            onPress={() => load(r.report_id)}>
            <Text style={{ fontSize: 11, color: detail?.report_id === r.report_id ? extraColors.white : extraColors.foregroundSoft }}>
              {r.period_start} ~ {r.period_end}
            </Text>
          </TouchableOpacity>
        ))}
      </View>
      {!reports.length && !busy && <EmptyState text="暂无 AI 周报；可点击“生成本周报告”" />}
      {detail && (
        <View style={S.card}>
          <Text style={S.title}>{detail.title}</Text>
          <Text style={S.meta}>
            {STATUS_LABEL[detail.status] ?? detail.status} · v{detail.current_revision ?? "-"} · {detail.generated_by ?? "-"}
          </Text>
          {detail.degraded && <Text style={S.warn}>数据降级：{detail.degraded_reason ?? "部分数据缺失"}（不要将缺失数据视为零业务）</Text>}
          {canManage && (
            <View style={S.actionRow}>
              {detail.status === "in_review" && (
                <>
                  <TouchableOpacity style={S.btn} onPress={() => approve(detail.report_id)}>
                    <Text style={S.btnText}>批准报告</Text>
                  </TouchableOpacity>
                  <TouchableOpacity style={S.btnGhost} onPress={() => reject(detail.report_id)}>
                    <Text style={S.btnGhostText}>退回草稿</Text>
                  </TouchableOpacity>
                </>
              )}
              {detail.status === "approved" && (
                <>
                  <TouchableOpacity style={S.btn} onPress={() => publish(detail.report_id)}>
                    <Text style={S.btnText}>发布</Text>
                  </TouchableOpacity>
                  <TouchableOpacity style={S.btnGhost} onPress={() => previewPublish(detail.report_id)}>
                    <Text style={S.btnGhostText}>预览</Text>
                  </TouchableOpacity>
                </>
              )}
              <TouchableOpacity style={S.btnGhost} onPress={() => regenerate(detail.report_id)}>
                <Text style={S.btnGhostText}>重生成</Text>
              </TouchableOpacity>
            </View>
          )}
          {detail.status === "approved" && (
            <View style={S.chipRow}>
              {["inbox", "feishu", "webhook", "telegram"].map((ch) => (
                <TouchableOpacity key={ch} style={[S.chip, channels.includes(ch) && S.chipActive]} onPress={() => toggleChannel(ch)}>
                  <Text style={{ fontSize: 11, color: channels.includes(ch) ? extraColors.white : extraColors.foregroundSoft }}>{ch}</Text>
                </TouchableOpacity>
              ))}
            </View>
          )}
          <Text style={S.body}>{detail.content_md}</Text>
          {!!preview && <Text style={S.preview}>{preview}</Text>}
          {!!revisions.length && (
            <Text style={S.meta}>
              历史版本：{revisions.slice(0, 3).map((v) => `v${v.revision}(${v.generated_by ?? "-"}${v.degraded ? "/降级" : ""})`).join(" · ")}
            </Text>
          )}
          {!!attempts.length && (
            <Text style={S.meta}>
              发布记录：{attempts.slice(0, 3).map((a) => `${a.channel}/${a.status}#${a.attempt_no}`).join(" · ")}
            </Text>
          )}
        </View>
      )}
      {batch && (
        <View style={S.card}>
          <View style={S.rowBetween}>
            <Text style={S.title}>复核项（{pending} 待决 / {batch.total}）</Text>
            {canManage && batch.items.some((i) => i.decision === "approve" || i.decision === "edit") && (
              <TouchableOpacity style={S.btn} onPress={commit}>
                <Text style={S.btnText}>提交已批准项</Text>
              </TouchableOpacity>
            )}
          </View>
          {batch.items.map((i) => (
            <View key={i.item_key} style={S.reviewItem}>
              <View style={{ flex: 1, paddingRight: 8 }}>
                <Text style={S.reviewTitle}>{i.summary}</Text>
                <Text style={S.meta}>{i.item_type} · {DECISION_LABEL[i.decision] ?? i.decision}{i.risk ? ` · 风险 ${i.risk}` : ""}</Text>
              </View>
              {canManage && i.decision === "pending" && (
                <View style={S.inlineActions}>
                  <TouchableOpacity style={S.miniBtn} onPress={() => decide(i.item_key, "approve")}>
                    <Text style={S.miniText}>通过</Text>
                  </TouchableOpacity>
                  <TouchableOpacity style={S.miniBtnGhost} onPress={() => decide(i.item_key, "reject")}>
                    <Text style={S.miniGhostText}>拒绝</Text>
                  </TouchableOpacity>
                </View>
              )}
            </View>
          ))}
          {!batch.items.length && <Text style={S.meta}>本报告没有复核项</Text>}
        </View>
      )}
    </ScrollView>
  );
}

const S = StyleSheet.create({
  actionRow: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginBottom: 10 },
  rowBetween: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginBottom: 6 },
  btn: { backgroundColor: colors.primary, borderRadius: 8, paddingHorizontal: 12, paddingVertical: 8 },
  btnDisabled: { opacity: 0.5 },
  btnText: { color: extraColors.white, fontSize: 12, fontWeight: "600" },
  btnGhost: { borderWidth: 1, borderColor: colors.border, borderRadius: 8, paddingHorizontal: 12, paddingVertical: 8 },
  btnGhostText: { color: colors.foreground, fontSize: 12 },
  chipRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginBottom: 8 },
  chip: { borderWidth: 1, borderColor: colors.border, borderRadius: 14, paddingHorizontal: 10, paddingVertical: 5 },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  card: { backgroundColor: colors.card, borderRadius: 10, padding: 14, marginBottom: 10 },
  title: { fontSize: 15, fontWeight: "600", color: colors.foreground },
  meta: { fontSize: 11, color: colors.mutedForeground, marginTop: 4 },
  warn: { fontSize: 11, color: extraColors.warning, backgroundColor: extraColors.warningBg, borderRadius: 6, padding: 6, marginTop: 6 },
  body: { fontSize: 13, lineHeight: 21, color: extraColors.foregroundSoft, marginTop: 10 },
  preview: { fontSize: 11, lineHeight: 18, color: extraColors.foregroundSoft, backgroundColor: colors.secondary, borderRadius: 6, padding: 8, marginTop: 8 },
  ok: { fontSize: 12, color: extraColors.success, backgroundColor: extraColors.successBg, borderRadius: 6, padding: 8, marginBottom: 8 },
  err: { fontSize: 12, color: colors.destructive, backgroundColor: extraColors.dangerBg, borderRadius: 6, padding: 8, marginBottom: 8 },
  reviewItem: { flexDirection: "row", alignItems: "center", paddingVertical: 8, borderTopWidth: 1, borderTopColor: extraColors.hairline },
  reviewTitle: { fontSize: 13, color: extraColors.foregroundSoft },
  inlineActions: { flexDirection: "row", gap: 6 },
  miniBtn: { backgroundColor: colors.primary, borderRadius: 6, paddingHorizontal: 8, paddingVertical: 4 },
  miniText: { color: extraColors.white, fontSize: 11 },
  miniBtnGhost: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 8, paddingVertical: 4 },
  miniGhostText: { color: extraColors.foregroundSoft, fontSize: 11 },
});
