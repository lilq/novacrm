/** 投标中心（P26/P27 APP 形态，双端 1:1 核心面）：申请列表 + 详情（状态机操作 / 分册只读预览 /
 * 报价跟踪 / 投标人员）。PRD §6 双端差异：分册富文本编辑与版本对比主战场在 PC——APP 提供
 * 只读预览 + 审定决定 + 递交；受理/审定=负责人（can_head），递交=发起人〔R22〕。 */
import React, { useCallback, useState } from "react";
import { Alert, FlatList, RefreshControl, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import { BidDiffPanel } from "../components/BidDiffPanel";
import { apiGet, apiPost, ApiError } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface Assignee { user_id: string; name?: string | null; lead?: boolean }
interface SectionVer { id: string; version: number; status: number; content: string; citations: { field: string; evidence: string }[] | null; creator_name?: string | null; time: string }
interface QuoteRow { id: string; amount: number; version: number; status: number; reviewer_name?: string | null; creator_name?: string | null }
interface DocRow { id: string; file_id: string; file_name?: string | null; parse_status: number }
interface Req {
  id: string; tender_name: string; tender_code: string | null;
  requester_name?: string | null; head_name?: string | null; assignees?: Assignee[];
  status: number; reject_reason?: string | null;
  tender_extract?: Record<string, unknown> | null; parse_low_confidence?: boolean; time: string;
  sections?: Record<string, SectionVer[]>; quotes?: QuoteRow[]; docs?: DocRow[];
  can_head?: boolean; can_edit?: boolean; is_requester?: boolean;
  /** 递交属商机侧动作（发起人/销售经理/管理员）；服务端判定，投标线只读（PRD §3.2） */
  can_deliver?: boolean;
}
const ST: Record<number, string> = { 0: "待受理", 1: "制作中", 2: "审定中", 3: "已同步", 4: "已递交", 20: "已拒绝", 21: "已撤回" };
const ST_COLOR: Record<number, string> = { 0: colors.mutedForeground, 1: colors.primary, 2: "#d97706", 3: extraColors.successSolid, 4: "#059669", 20: colors.destructive, 21: extraColors.subtle };
const PARSE_ST: Record<number, string> = { 0: "待解析", 1: "解析中", 2: "已解析", 3: "低置信·待人工", 4: "解析失败" };
const SECTION_NAMES: Record<number, string> = { 1: "商务标", 2: "资信标", 3: "技术标" };

/** V3-P1-6：招标文件版面/表格摘要（页码回看）。 */
function TenderLayoutMeta({ extract }: { extract?: Record<string, unknown> | null }) {
  const lay = (extract?.layout ?? null) as {
    engine?: string; tables?: number; degraded?: boolean;
    blocks?: { page?: number | null }[];
  } | null;
  if (!lay) return null;
  return (
    <Text style={styles.meta}>
      版面：{lay.engine ?? "-"} · 表格 {lay.tables ?? 0} 个 · {lay.degraded ? "降级" : "正常"}
      {lay.blocks?.length ? ` · 首块页码 ${lay.blocks[0]?.page ?? "-"}` : ""}
    </Text>
  );
}

export default function BidScreen() {
  const [rows, setRows] = useState<Req[]>([]);
  const [detail, setDetail] = useState<Req | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [secTab, setSecTab] = useState(3);
  // V3-P1-1：投标多 Agent 管道进度/断点续跑
  const [pipeline, setPipeline] = useState<{
    status: string; progress?: number; resumable?: boolean;
    nodes?: { node: string; status: string; error?: string | null }[];
    defects?: unknown[]; risk_list?: unknown[];
  } | null>(null);
  const [pipeBusy, setPipeBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      setRows(await apiGet<Req[]>("/bid/requests?view=all"));
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const openDetail = async (id: string) => {
    try {
      setDetail(await apiGet<Req>(`/bid/requests/${id}`));
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "加载失败");
    }
  };

  const act = async (path: string, body?: object, ask?: string) => {
    if (ask) {
      const reason = await new Promise<string | null>((resolve) => {
        Alert.prompt(ask, "请输入理由（必填）", (t: string | null) => resolve(t), undefined, "");
      });
      if (!reason || !reason.trim()) return;
      body = { ...(body ?? {}), reason };
    }
    setBusy(true);
    try {
      await apiPost(`/bid/${path}`, body ?? {});
      await openDetail(detail!.id);
      await load();
    } catch (e) {
      Alert.alert("操作失败", e instanceof ApiError ? e.message : "请稍后重试");
    } finally {
      setBusy(false);
    }
  };

  const runPipeline = async (id: string, resume: boolean) => {
    setPipeBusy(true);
    setPipeline(null);
    try {
      await apiPost(`/bid/requests/${id}/pipeline/${resume ? "resume" : "draft"}`, {});
      for (let i = 0; i < 20; i++) {
        await new Promise<void>((r) => setTimeout(r, 3000));
        const st = await apiGet<{ status: string; progress?: number; resumable?: boolean;
          nodes?: { node: string; status: string; error?: string | null }[];
          defects?: unknown[]; risk_list?: unknown[] }>(`/bid/requests/${id}/pipeline/status`);
        setPipeline(st);
        if (st.status === "done") break;
      }
    } catch (e) {
      Alert.alert("管道执行失败", e instanceof ApiError ? e.message : "请稍后重试");
    } finally {
      setPipeBusy(false);
    }
  };

  const renderActions = (d: Req) => (
    <View style={styles.actions}>
      {d.can_head && d.status === 0 && (
        <>
          <TouchableOpacity style={[styles.actBtn, styles.primary]} disabled={busy} onPress={() => act(`requests/${d.id}/accept`)}>
            <Text style={styles.actText}>受理（→制作中）</Text>
          </TouchableOpacity>
          <TouchableOpacity style={[styles.actBtn, styles.danger]} disabled={busy}
            onPress={() => act(`requests/${d.id}/close`, { target: 20 }, "拒绝受理理由")}>
            <Text style={[styles.actText, { color: colors.destructive }]}>拒绝受理</Text>
          </TouchableOpacity>
        </>
      )}
      {d.is_requester && d.status === 0 && (
        <TouchableOpacity style={styles.actBtn} disabled={busy} onPress={() => act(`requests/${d.id}/close`, { target: 21 })}>
          <Text style={styles.actText}>撤回（受理前）</Text>
        </TouchableOpacity>
      )}
      {d.can_edit && d.status === 1 && (
        <TouchableOpacity style={[styles.actBtn, styles.primary]} disabled={busy} onPress={() => act(`requests/${d.id}/submit`)}>
          <Text style={styles.actText}>提交审定（→审定中）</Text>
        </TouchableOpacity>
      )}
      {d.can_head && d.status === 2 && (
        <>
          <TouchableOpacity style={[styles.actBtn, styles.success]} disabled={busy} onPress={() => act(`requests/${d.id}/decide`, { decision: "approve" })}>
            <Text style={styles.actText}>审定通过（同步 CRM）</Text>
          </TouchableOpacity>
          <TouchableOpacity style={[styles.actBtn, styles.danger]} disabled={busy}
            onPress={() => act(`requests/${d.id}/decide`, { decision: "reject" }, "打回理由")}>
            <Text style={[styles.actText, { color: colors.destructive }]}>打回</Text>
          </TouchableOpacity>
        </>
      )}
      {d.can_deliver && d.status === 3 && (
        <TouchableOpacity style={[styles.actBtn, styles.success]} disabled={busy} onPress={() => act(`requests/${d.id}/deliver`)}>
          <Text style={styles.actText}>递交（营销线动作）</Text>
        </TouchableOpacity>
      )}
    </View>
  );

  return (
    <View style={{ flex: 1, backgroundColor: extraColors.surfaceAlt }}>
      <FlatList
        data={rows}
        keyExtractor={(i) => i.id}
        contentContainerStyle={{ padding: 16 }}
        refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
        renderItem={({ item }) => (
          <TouchableOpacity style={styles.card} onPress={() => openDetail(item.id)}>
            <View style={{ flexDirection: "row", alignItems: "center" }}>
              <Text style={styles.title} numberOfLines={1}>{item.tender_name}</Text>
              <Text style={{ marginLeft: "auto", fontSize: 12, fontWeight: "600", color: ST_COLOR[item.status] ?? colors.mutedForeground }}>
                {ST[item.status] ?? item.status}
              </Text>
            </View>
            <Text style={styles.meta}>发起 {item.requester_name ?? "-"} · 负责 {item.head_name ?? "-"}{item.tender_code ? ` · ${item.tender_code}` : ""}</Text>
          </TouchableOpacity>
        )}
        ListEmptyComponent={<EmptyState text={err ?? "暂无投标申请（PC 发起后这里实时跟踪）"} />}
      />
      {detail && (
        <View style={styles.modalMask}>
          <View style={styles.modalBody}>
            <Text style={styles.modalTitle}>{detail.tender_name}</Text>
            <Text style={styles.meta}>状态：{ST[detail.status]} · 发起 {detail.requester_name ?? "-"}{detail.head_name ? ` · 负责 ${detail.head_name}` : ""}</Text>
            {!!detail.assignees?.length && (
              <Text style={styles.meta}>投标人员：{detail.assignees.map((a) => a.name ?? a.user_id).join("、")}</Text>
            )}
            {detail.reject_reason ? <Text style={[styles.meta, { color: colors.destructive }]}>拒绝/打回：{detail.reject_reason}</Text> : null}
            {renderActions(detail)}

            {/* V3-P1-1：AI 起草管道（多 Agent + 断点续跑；产物仍落草稿区，人审定） */}
            <View style={{ marginTop: 10, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: extraColors.hairline, paddingTop: 8 }}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                <Text style={styles.meta}>AI 起草管道</Text>
                <TouchableOpacity style={styles.smallBtn} disabled={pipeBusy} onPress={() => runPipeline(detail.id, false)}>
                  <Text style={styles.smallBtnText}>{pipeBusy ? "执行中…" : "启动"}</Text>
                </TouchableOpacity>
                {(pipeline?.resumable || pipeline?.status === "running") && (
                  <TouchableOpacity style={styles.smallBtn} disabled={pipeBusy} onPress={() => runPipeline(detail.id, true)}>
                    <Text style={styles.smallBtnText}>断点续跑</Text>
                  </TouchableOpacity>
                )}
              </View>
              {pipeline && (
                <Text style={styles.meta}>
                  状态 {pipeline.status} · 进度 {Math.round((pipeline.progress ?? 0) * 100)}% ·
                  节点 {(pipeline.nodes ?? []).map((n) => `${n.node}:${n.status}`).join(" → ") || "—"}
                </Text>
              )}
              {!!pipeline?.defects?.length && <Text style={[styles.meta, { color: "#d97706" }]}>缺陷 {pipeline.defects.length} 项——修订后重新运行</Text>}
            </View>

            {/* 分册只读预览（PC 富文本编辑；APP 预览 + 审定态标识，PRD §6 双端差异） */}
            {!!detail.sections && (
              <View style={{ marginTop: 10 }}>
                <View style={{ flexDirection: "row", gap: 8 }}>
                  {[1, 2, 3].map((st) => (
                    <TouchableOpacity key={st} onPress={() => setSecTab(st)}>
                      <Text style={{ fontSize: 12, color: secTab === st ? colors.primary : extraColors.subtle, fontWeight: "600" }}>{SECTION_NAMES[st]}</Text>
                    </TouchableOpacity>
                  ))}
                </View>
                {(detail.sections[String(secTab)] ?? []).slice(0, 2).map((v) => (
                  <View key={v.id} style={styles.sectionCard}>
                    <Text style={styles.meta}>v{v.version}{v.status === 1 ? " · 已审" : " · 草稿"} · {v.creator_name}</Text>
                    <Text style={styles.sectionText} numberOfLines={6}>{v.content}</Text>
                    {!!v.citations?.length && (
                      <Text style={styles.evidence}>引用：{v.citations.map((c) => c.evidence).join("；").slice(0, 80)}</Text>
                    )}
                  </View>
                ))}
                {!detail.sections[String(secTab)]?.length && <Text style={styles.meta}>{SECTION_NAMES[secTab]}暂无内容（PC 端制作）</Text>}
                {(detail.sections[String(secTab)] ?? []).length >= 2 && (
                  <BidDiffPanel oldText={(detail.sections[String(secTab)] ?? [])[1].content}
                    newText={(detail.sections[String(secTab)] ?? [])[0].content} />
                )}
              </View>
            )}

            {detail.quotes?.length ? (
              detail.quotes.map((q) => (
                <Text key={q.id} style={styles.quote}>
                  报价 v{q.version}：{q.amount.toLocaleString()} 元 · {q.status === 3 ? "已同步" : q.status === 2 ? "已审定" : q.status === 1 ? "待审定" : "草稿"}
                  {q.reviewer_name ? `（审定 ${q.reviewer_name}）` : ""}
                </Text>
              ))
            ) : (
              <Text style={styles.meta}>暂无可见报价（审定通过后对销售可见〔R15〕）</Text>
            )}
            {!!detail.docs?.length && (
              <Text style={styles.meta}>招标文件：{detail.docs.map((x) => `${x.file_name ?? x.file_id}（${PARSE_ST[x.parse_status] ?? "?"}）`).join("、")}</Text>
            )}
            {detail.parse_low_confidence && <Text style={[styles.meta, { color: "#d97706" }]}>解析低置信——请到 PC 端人工补录确认</Text>}
            <TenderLayoutMeta extract={detail.tender_extract} />
            <TouchableOpacity style={styles.closeBtn} onPress={() => setDetail(null)}>
              <Text style={{ textAlign: "center", color: extraColors.foregroundSoft }}>关闭</Text>
            </TouchableOpacity>
          </View>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 10 },
  title: { fontSize: 14, fontWeight: "600", flex: 1, marginRight: 8 },
  meta: { fontSize: 11, color: extraColors.subtle, marginTop: 3 },
  modalMask: { position: "absolute", inset: 0, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 20 } as never,
  modalBody: { backgroundColor: extraColors.white, borderRadius: 14, padding: 20, maxHeight: "88%" },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 8 },
  quote: { fontSize: 12, color: extraColors.foregroundSoft, marginTop: 6 },
  closeBtn: { backgroundColor: extraColors.hairline, borderRadius: 8, padding: 10, marginTop: 14 },
  actions: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 10 },
  actBtn: { backgroundColor: colors.secondary, borderRadius: 8, paddingVertical: 8, paddingHorizontal: 10, marginRight: 8, marginTop: 6 },
  primary: { backgroundColor: colors.primary },
  success: { backgroundColor: extraColors.successSolid },
  danger: { backgroundColor: extraColors.dangerBg },
  actText: { fontSize: 12, color: extraColors.white, fontWeight: "600" },
  sectionCard: { backgroundColor: extraColors.canvas, borderRadius: 8, padding: 8, marginTop: 6 },
  sectionText: { fontSize: 12, color: "#4b5563", lineHeight: 17 },
  evidence: { fontSize: 10, color: extraColors.successSolid, marginTop: 4 },
  smallBtn: { borderWidth: 1, borderColor: colors.border, borderRadius: 6, paddingHorizontal: 8, paddingVertical: 4 },
  smallBtnText: { fontSize: 11, color: extraColors.foregroundSoft },
});
