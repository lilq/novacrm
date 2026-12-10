/** 商机看板（P12，移动端简化形态）：阶段分组 + 点卡片选阶段推进。
 *  阶段准入闸门（STAGE.GATE_NOT_PASSED 结构化缺失）→ 弹窗内当场补全后重推进；
 *  拖到中标/失标（终态）→ 分析报告归档表单（报告归档后方可置终态，legacy PRD §5.10）。 */

import React, { useCallback, useState } from "react";
import { View, Text, ScrollView, StyleSheet, RefreshControl, TouchableOpacity, Modal, TextInput } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { apiGet, apiPatch, apiPost, ApiError } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface Stage { id: number; code: string; name: string; is_terminal: boolean; end_type: number | null }
interface Opp { id: number; project_name: string; stage_code: string | null; estimate_amount: number | null; end_type: number | null }
interface MissingItem { field: string; label: string; type: string; options?: (number | string)[] }

const BIDDING_LABELS: Record<string, string> = { "1": "公开招标", "2": "邀请招标", "3": "定向议标" };
const LOST_REASONS: { code: string; label: string }[] = [
  { code: "price", label: "价格差距" },
  { code: "qualification", label: "资质短板" },
  { code: "technology", label: "技术不足" },
  { code: "competitor", label: "竞对更强" },
  { code: "give_up", label: "客户放弃" },
  { code: "other", label: "其他" },
];

export default function BoardScreen({ navigation }: { navigation?: { navigate: (s: string, p?: object) => void } }) {
  const [stages, setStages] = useState<Stage[]>([]);
  const [opps, setOpps] = useState<Opp[]>([]);
  const [loading, setLoading] = useState(false);
  const [pick, setPick] = useState<Opp | null>(null);
  const [missing, setMissing] = useState<MissingItem[]>([]);
  const [gateMsg, setGateMsg] = useState<string | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [target, setTarget] = useState<string | null>(null); // 非终态推进目标（补全后重推进）
  const [reportFor, setReportFor] = useState<{ opp: Opp; endType: 1 | 2; name: string } | null>(null);
  const [report, setReport] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [st, op] = await Promise.all([
        apiGet<Stage[]>("/fields-flow/stages"),
        apiGet<Opp[]>("/opportunities?page_size=200"),
      ]);
      setStages(st);
      setOpps(op);
    } finally {
      setLoading(false);
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  const openCard = (opp: Opp) => {
    setPick(opp);
    setMissing([]);
    setGateMsg(null);
    setTarget(null);
    setValues({});
  };

  const advance = async (opp: Opp, stage: string) => {
    if (opp.stage_code === stage) return;
    setBusy(true);
    setGateMsg(null);
    try {
      await apiPost(`/opportunities/${opp.id}/stage`, { stage_code: stage });
      setPick(null);
      await load();
    } catch (e) {
      if (e instanceof ApiError && e.code === "STAGE.GATE_NOT_PASSED") {
        const ms = (e.detail as { detail?: { missing?: MissingItem[] } } | undefined)?.detail?.missing ?? [];
        setTarget(stage);
        setMissing(ms);
        setGateMsg(ms.map((m) => `缺：${m.label}`).join("；"));
      } else {
        setGateMsg(e instanceof Error ? e.message : "推进失败");
      }
    } finally {
      setBusy(false);
    }
  };

  const saveAndAdvance = async () => {
    if (!pick || !target) return;
    setBusy(true);
    setGateMsg(null);
    try {
      const payload: Record<string, unknown> = {};
      for (const m of missing) {
        if (m.type === "prerequisite") continue;
        const v = values[m.field];
        payload[m.field] = m.type === "select" ? (v ? Number(v) : null) : v || null;
      }
      await apiPatch(`/opportunities/${pick.id}`, payload);
      await apiPost(`/opportunities/${pick.id}/stage`, { stage_code: target });
      setPick(null);
      await load();
    } catch (e) {
      setGateMsg(e instanceof Error ? e.message : "保存失败");
    } finally {
      setBusy(false);
    }
  };

  /** 终态（中标/失标）：归档分析报告 → 置终态。 */
  const submitReport = async () => {
    if (!reportFor) return;
    const summaryLen = (report.summary ?? "").trim().length;
    if (summaryLen < 10) {
      setGateMsg(`分析摘要至少 10 个字（当前 ${summaryLen} 字）`);
      return;
    }
    if (reportFor.endType === 2 && !report.close_reason_code) {
      setGateMsg("输单原因必填");
      return;
    }
    setBusy(true);
    setGateMsg(null);
    try {
      const sections: Record<string, string> = { summary: report.summary };
      for (const k of ["price_review", "qualification", "technology", "competitor", "reason"]) {
        if (report[k]) sections[k] = report[k];
      }
      await apiPost(`/opportunities/${reportFor.opp.id}/win-loss-report`, { type: reportFor.endType, summary: report.summary, ...sections });
      await apiPost(`/opportunities/${reportFor.opp.id}/end`, {
        end_type: reportFor.endType,
        close_reason_code: reportFor.endType === 2 ? report.close_reason_code : null,
        end_reason: report.end_reason || null,
      });
      setReportFor(null);
      setReport({});
      await load();
    } catch (e) {
      setGateMsg(e instanceof Error ? e.message : "归档失败");
    } finally {
      setBusy(false);
    }
  };

  const cols = stages; // 终态列同样渲染（拖入走报告/关闭流程）
  const cards = opps;
  const live = cards.filter((o) => o.end_type == null);
  const ended = cards.filter((o) => o.end_type != null);

  return (
    <View style={{ flex: 1 }}>
      {/* P11 商机列表入口（双端 1:1）：看板是阶段推进主战场，列表/搜索/详情见 P11/P13 */}
      {navigation && (
        <TouchableOpacity style={styles.listLink} onPress={() => navigation.navigate("OppList")}>
          <Text style={styles.listLinkText}>☰ 列表视图（搜索 / 详情时间线）</Text>
        </TouchableOpacity>
      )}
      <ScrollView horizontal style={{ flex: 1 }} contentContainerStyle={{ padding: 12 }}>
        {cols.map((s) => {
          const list = live.filter((c) => c.stage_code === s.code);
          const endedList = ended.filter((c) => c.stage_code === s.code);
          return (
            <View key={s.code} style={styles.col}>
              <View style={styles.colHead}>
                <Text style={styles.colTitle}>{s.name}</Text>
                <Text style={styles.colCount}>{list.length + endedList.length}</Text>
              </View>
              {list.map((c) => (
                <TouchableOpacity key={c.id} style={styles.card} onPress={() => openCard(c)}>
                  <Text style={styles.cardTitle} numberOfLines={2}>{c.project_name}</Text>
                  <Text style={styles.cardMeta}>{c.estimate_amount != null ? `${Number(c.estimate_amount).toLocaleString()} 元` : "金额未填"}</Text>
                </TouchableOpacity>
              ))}
              {endedList.map((c) => (
                <TouchableOpacity
                  key={c.id}
                  style={[styles.card, { opacity: c.end_type === 1 ? 0.75 : 0.55 }]}
                  onPress={() => c.end_type === 1 && openCard(c)}
                >
                  <Text style={[styles.cardTitle, { textDecorationLine: "line-through", color: colors.mutedForeground }]} numberOfLines={2}>{c.project_name}</Text>
                  {c.end_type === 1 && <Text style={[styles.cardMeta, { color: colors.primary }]}>点击 → 合同签订</Text>}
                </TouchableOpacity>
              ))}
              {!list.length && !endedList.length && <Text style={styles.colEmpty}>空</Text>}
            </View>
          );
        })}
        {!cols.length && !loading && <Text style={styles.colEmpty}>本租户尚无阶段模板</Text>}
      </ScrollView>

      {/* 阶段推进/闸门补全弹窗 */}
      <Modal visible={pick != null} transparent animationType="slide" onRequestClose={() => setPick(null)}>
        <View style={styles.modalMask}>
          <ScrollView style={styles.modalScroll} contentContainerStyle={styles.modalBody}>
            <Text style={styles.modalTitle}>推进阶段：{pick?.project_name}</Text>
            {cols.filter((s) => !s.is_terminal).map((s) => (
              <TouchableOpacity
                key={s.code}
                style={[styles.stageOption, pick?.stage_code === s.code && styles.stageOptionOn]}
                onPress={() => pick && advance(pick, s.code)}
                disabled={busy}
              >
                <Text style={[styles.stageOptionText, pick?.stage_code === s.code && { color: extraColors.white }]}>
                  {s.name}{pick?.stage_code === s.code ? "（当前）" : ""}
                </Text>
              </TouchableOpacity>
            ))}
            {/* 终态（中标/失标/合同签订）：进入报告/签约流程 */}
            <View style={{ borderTopWidth: 1, borderTopColor: extraColors.hairline, marginVertical: 8 }} />
            <Text style={styles.gateErr}>{pick?.end_type === 1 ? "中标后下一步：" : "置终态（须先归档分析报告）："}</Text>
            {pick?.end_type === 1 && (
              <TouchableOpacity style={[styles.stageOption, { backgroundColor: "#0ea5e9", borderColor: "#0ea5e9" }]}
                onPress={async () => {
                  if (!pick) return;
                  setBusy(true);
                  try {
                    await apiPost(`/opportunities/${pick.id}/end`, { end_type: 3 });
                    setPick(null);
                    await load();
                  } catch (e) { setGateMsg(e instanceof Error ? e.message : "置合同签订失败"); } finally { setBusy(false); }
                }} disabled={busy}>
                <Text style={{ color: extraColors.white, textAlign: "center", fontWeight: "600" }}>📝 合同签订（对应合同管理）</Text>
              </TouchableOpacity>
            )}
            <TouchableOpacity style={[styles.stageOption, { borderColor: extraColors.successSolid }]}
              onPress={() => pick && setReportFor({ opp: pick, endType: 1, name: "中标" })} disabled={busy}>
              <Text style={[styles.stageOptionText, { color: extraColors.successSolid }]}>🏆 中标（填中标分析报告）</Text>
            </TouchableOpacity>
            <TouchableOpacity style={[styles.stageOption, { borderColor: colors.destructive }]}
              onPress={() => pick && setReportFor({ opp: pick, endType: 2, name: "失标" })} disabled={busy}>
              <Text style={[styles.stageOptionText, { color: colors.destructive }]}>失标（填失标分析报告）</Text>
            </TouchableOpacity>

            {(missing.length > 0 || gateMsg) && (
              <View style={styles.gateBox}>
                <Text style={styles.gateErr}>{gateMsg}</Text>
                {missing.filter((m) => m.type !== "prerequisite").map((m) => (
                  <View key={m.field}>
                    <Text style={styles.fieldLabel}>{m.label} *</Text>
                    {m.type === "select" ? (
                      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
                        {(m.options ?? []).map((o) => (
                          <TouchableOpacity
                            key={String(o)}
                            style={[styles.optChip, values[m.field] === String(o) && styles.optChipOn]}
                            onPress={() => setValues({ ...values, [m.field]: String(o) })}
                          >
                            <Text style={[styles.optChipText, values[m.field] === String(o) && { color: extraColors.white, fontWeight: "600" }]}>
                              {BIDDING_LABELS[String(o)] ?? String(o)}
                            </Text>
                          </TouchableOpacity>
                        ))}
                      </View>
                    ) : (
                      <TextInput
                        style={styles.input}
                        placeholder={m.type === "datetime" ? "YYYY-MM-DDTHH:MM" : m.type === "date" ? "YYYY-MM-DD" : m.label}
                        value={values[m.field] ?? ""}
                        onChangeText={(v) => setValues({ ...values, [m.field]: v })}
                      />
                    )}
                  </View>
                ))}
                {missing.some((m) => m.type !== "prerequisite") && (
                  <TouchableOpacity style={styles.saveButton} onPress={saveAndAdvance} disabled={busy}>
                    <Text style={{ color: extraColors.white, textAlign: "center", fontWeight: "600" }}>
                      {busy ? "保存中…" : "补全并推进"}
                    </Text>
                  </TouchableOpacity>
                )}
              </View>
            )}
            <TouchableOpacity style={[styles.stageOption, { backgroundColor: extraColors.hairline }]} onPress={() => setPick(null)}>
              <Text style={[styles.stageOptionText, { color: extraColors.foregroundSoft }]}>取消</Text>
            </TouchableOpacity>
          </ScrollView>
        </View>
      </Modal>

      {/* 中标/失标分析报告表单 */}
      <Modal visible={reportFor != null} transparent animationType="slide" onRequestClose={() => setReportFor(null)}>
        <View style={styles.modalMask}>
          <ScrollView style={styles.modalScroll} contentContainerStyle={styles.modalBody}>
            <Text style={styles.modalTitle}>
              {reportFor?.endType === 1 ? "🏆 中标分析报告" : "失标分析报告"}：{reportFor?.opp.project_name}
            </Text>
            <Text style={styles.fieldLabel}>分析摘要 *（≥10 字）</Text>
            <TextInput style={[styles.input, { height: 72 }]} multiline
              placeholder={reportFor?.endType === 1 ? "赢点小结：为什么中标…" : "输点小结：为什么失标…"}
              value={report.summary ?? ""} onChangeText={(v) => setReport({ ...report, summary: v })} />
            {(reportFor?.endType === 1
              ? [["price_review", "报价水平（赢点）"], ["qualification", "资质匹配"], ["technology", "技术方案"], ["competitor", "客户关系"]]
              : [["price_review", "价格差距（输点）"], ["qualification", "资质短板"], ["technology", "技术不足"], ["competitor", "竞对情况"]]
            ).map(([k, label]) => (
              <View key={k}>
                <Text style={styles.fieldLabel}>{label}</Text>
                <TextInput style={styles.input} value={report[k] ?? ""} onChangeText={(v) => setReport({ ...report, [k]: v })} />
              </View>
            ))}
            {reportFor?.endType === 2 && (
              <>
                <Text style={styles.fieldLabel}>输单原因 *</Text>
                <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
                  {LOST_REASONS.map((r) => (
                    <TouchableOpacity key={r.code} style={[styles.optChip, report.close_reason_code === r.code && styles.optChipOn]}
                      onPress={() => setReport({ ...report, close_reason_code: r.code })}>
                      <Text style={[styles.optChipText, report.close_reason_code === r.code && { color: extraColors.white, fontWeight: "600" }]}>{r.label}</Text>
                    </TouchableOpacity>
                  ))}
                </View>
                <Text style={styles.fieldLabel}>输单备注</Text>
                <TextInput style={styles.input} value={report.end_reason ?? ""} onChangeText={(v) => setReport({ ...report, end_reason: v })} />
              </>
            )}
            {gateMsg ? <Text style={styles.gateErr}>{gateMsg}</Text> : null}
            <TouchableOpacity style={[styles.stageOption, { backgroundColor: reportFor?.endType === 1 ? extraColors.successSolid : colors.destructive, borderColor: "transparent" }]}
              onPress={submitReport} disabled={busy}>
              <Text style={{ color: extraColors.white, textAlign: "center", fontWeight: "600" }}>
                {busy ? "归档中…" : `归档报告并置「${reportFor?.name ?? ""}」`}
              </Text>
            </TouchableOpacity>
            <TouchableOpacity style={[styles.stageOption, { backgroundColor: extraColors.hairline }]} onPress={() => setReportFor(null)}>
              <Text style={[styles.stageOptionText, { color: extraColors.foregroundSoft }]}>取消</Text>
            </TouchableOpacity>
          </ScrollView>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  col: { width: 220, marginRight: 10, backgroundColor: "#eef0f3", borderRadius: 12, padding: 8 },
  colHead: { flexDirection: "row", justifyContent: "space-between", paddingHorizontal: 4, paddingTop: 2, paddingBottom: 6 },
  colTitle: { fontSize: 14, fontWeight: "600", color: extraColors.foregroundSoft },
  colCount: { fontSize: 12, color: colors.mutedForeground, backgroundColor: extraColors.white, borderRadius: 8, paddingHorizontal: 7, overflow: "hidden" },
  card: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 8 },
  cardTitle: { fontSize: 13, fontWeight: "600" },
  cardMeta: { fontSize: 11, color: colors.mutedForeground, marginTop: 3 },
  colEmpty: { fontSize: 12, color: extraColors.subtle, textAlign: "center", padding: 16 },
  listLink: { padding: 10, backgroundColor: "#eff6ff", borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: "#bfdbfe" },
  listLinkText: { color: colors.primary, fontSize: 12, fontWeight: "600" },
  modalMask: { flex: 1, backgroundColor: "rgba(0,0,0,0.4)", justifyContent: "center", padding: 24 },
  modalScroll: { maxHeight: 560 },
  modalBody: { backgroundColor: extraColors.white, borderRadius: 14, padding: 20 },
  modalTitle: { fontSize: 15, fontWeight: "600", marginBottom: 12 },
  stageOption: { borderWidth: 1, borderColor: colors.border, borderRadius: 10, padding: 11, marginBottom: 8 },
  stageOptionOn: { backgroundColor: colors.primary, borderColor: colors.primary },
  stageOptionText: { fontSize: 14, color: extraColors.foregroundSoft, textAlign: "center" },
  gateBox: { backgroundColor: "#fffbeb", borderWidth: 1, borderColor: "#fcd34d", borderRadius: 10, padding: 12, marginBottom: 8 },
  gateErr: { fontSize: 13, color: extraColors.warning, marginBottom: 8, lineHeight: 19 },
  fieldLabel: { fontSize: 12, color: colors.mutedForeground, marginTop: 6, marginBottom: 4 },
  input: { backgroundColor: extraColors.surfaceAlt, borderRadius: 10, padding: 10, fontSize: 14 },
  optChip: { borderWidth: 1, borderColor: colors.border, borderRadius: 8, paddingHorizontal: 12, paddingVertical: 6 },
  optChipOn: { backgroundColor: colors.primary, borderColor: colors.primary },
  optChipText: { fontSize: 13, color: extraColors.foregroundSoft },
  saveButton: { backgroundColor: colors.primary, borderRadius: 10, padding: 12, marginTop: 4 },
});
