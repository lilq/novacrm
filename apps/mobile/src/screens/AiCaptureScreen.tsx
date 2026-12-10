/** AI 录入（APP 主场）：粘贴/拍照/口述拜访记录 → 大模型结构化抽取（证据回指）→ 人确认写库。
 * I6：拍照 OCR（名片/招标文件，EXIF 剥离 + RapidOCR）与语音纪要（自托管 ASR）双入口，
 * 识别文本回填输入框进入同一 AI 录入链路（拍照建档，PRD §5.10/§6 APP 主场）。 */

import { EmptyState } from "../components/ui";
import React, { useRef, useState } from "react";
import { Alert, PermissionsAndroid, Platform, ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { launchCamera, launchImageLibrary } from "react-native-image-picker";
import AudioRecorderPlayer, { AVEncodingOption } from "react-native-audio-recorder-player";

import { apiPost } from "../api/client";
import { ocrPhoto, transcribeAudio, voiceAgent } from "../api/media";
import { AiBadge, AiUiRenderer, UiComponentSpec } from "../components/aiui";
import { colors, extraColors } from "../theme/tokens";

interface CaptureResult {
  action_id: string;
  run_id: string;
  status: string;
  extraction: Record<string, unknown>;
  endpoint: string;
  tokens: { in: number; out: number };
  latency_ms: number;
  evidence_tier: string;
}

const FIELDS: [string, string][] = [
  ["project_name", "项目名称"],
  ["customer_name", "客户单位"],
  ["contact_name", "联系人"],
  ["contact_mobile", "联系电话"],
  ["intent_amount", "意向金额（元）"],
  ["tender_code", "招标编号"],
  ["stage_hint", "阶段判断"],
  ["commitment", "客户承诺"],
  ["risk", "风险提示"],
  ["next_step", "下一步建议"],
];

export default function AiCaptureScreen({ navigation }: { navigation: { goBack: () => void; navigate: (s: string, p?: object) => void } }) {
  const [raw, setRaw] = useState("");
  const [result, setResult] = useState<CaptureResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [establish, setEstablish] = useState(true); // C-R01：默认确认即立项（四对象落库）
  const [stage, setStage] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);
  const [recordMode, setRecordMode] = useState<"note" | "agent">("note");
  const [voiceResult, setVoiceResult] = useState<{
    answer?: string; intent?: string; plan_id?: string | null;
    components?: UiComponentSpec[]; degraded?: boolean;
  } | null>(null);
  const recorder = useRef<AudioRecorderPlayer | null>(null);

  const capture = async () => {
    if (raw.trim().length < 10) {
      Alert.alert("提示", "请输入至少 10 个字的拜访/沟通记录");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const data = await apiPost<CaptureResult>("/ai/capture", { raw_text: raw.trim() });
      setResult(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "解析失败");
    } finally {
      setBusy(false);
    }
  };

  const decide = async (confirm: boolean) => {
    if (!result) return;
    setBusy(true);
    try {
      // C-R01 多对象智能建档：确认即立项——同一事务生成 客户+联系人+商机 三对象并回填链路
      const d = await apiPost<{ status: string; lead_id?: number; customer_id?: number;
                                establish_error?: string }>(
        `/ai/actions/${result.action_id}/confirm`,
        { confirm, establish, args_override: Object.keys(edited).length ? edited : undefined });
      if (d.status === "confirmed" && d.lead_id) {
        if (d.establish_error) {
          setError(`线索已保存，但立项失败：${d.establish_error}`);
          return;
        }
        Alert.alert(
          establish ? "已创建线索并立项" : "已创建线索",
          establish
            ? `线索 ${String(d.lead_id).slice(-8)} + 客户/联系人/商机 已同步创建（同一事务）`
            : `线索编号 ${String(d.lead_id).slice(-8)}，可在「线索」Tab 查看`,
          [
            { text: "查看线索", onPress: () => navigation.navigate("LeadDetail", { id: d.lead_id! }) },
            { text: "返回", onPress: () => navigation.goBack() },
          ]);
      } else {
        navigation.goBack();
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };

  /** 拍照前先运行时请求 CAMERA——Manifest 声明了该权限就必须运行时获取（image-picker 8 硬校验）。 */
  const ensureCamera = async (): Promise<boolean> => {
    if (Platform.OS !== "android") return true;
    const granted = await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.CAMERA!,
      { title: "相机权限", message: "拍照建档（名片/招标文件 OCR）需要使用相机", buttonPositive: "允许", buttonNegative: "拒绝" });
    if (granted !== PermissionsAndroid.RESULTS.GRANTED) {
      setError("未授予相机权限——拍照建档不可用，可用「相册选图」代替");
      return false;
    }
    return true;
  };

  const pickPhoto = async (fromCamera: boolean) => {
    if (fromCamera && !(await ensureCamera())) return;
    const opts = { mediaType: "photo" as const };
    const runner = fromCamera ? launchCamera : launchImageLibrary;
    runner(opts, async (res) => {
      const a = res.assets?.[0];
      if (!a?.uri) {
        if (res.errorMessage) setError(res.errorMessage);
        return;
      }
      setBusy(true);
      setError(null);
      try {
        const { text, lowConfidence } = await ocrPhoto(
          { uri: a.uri, name: a.fileName ?? `photo_${Date.now()}.jpg`, type: a.type ?? "image/jpeg" },
          setStage);
        setRaw((prev) => (prev ? `${prev}\n${text}` : text));
        if (lowConfidence) setError("OCR 置信较低——请核对文本后再解析");
      } catch (e) {
        setError(e instanceof Error ? e.message : "OCR 失败");
      } finally {
        setBusy(false);
        setStage(null);
      }
    });
  };

  const startRecording = async (mode: "note" | "agent" = "note") => {
    try {
      setRecordMode(mode);
      if (Platform.OS === "android") {
        const granted = await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.RECORD_AUDIO!,
          { title: "录音权限", message: "语音纪要/语音助手需要录制会议或提问", buttonPositive: "允许", buttonNegative: "拒绝" });
        if (granted !== PermissionsAndroid.RESULTS.GRANTED) {
          setError("未授予录音权限——语音能力不可用");
          return;
        }
      }
      // 不传 uri → 原生层写应用缓存目录（cacheDir/sound.m4a）；实测传相对路径会写到只读根目录（EROFS）
      recorder.current = recorder.current ?? new AudioRecorderPlayer();
      await recorder.current.startRecorder(undefined, {
        AudioEncoderAndroid: 3, // AAC
        AudioSourceAndroid: 6,  // VOICE_RECOGNITION（近讲语音优化）
        AVFormatIDKeyIOS: AVEncodingOption.aac,
      });
      setRecording(true);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "录音启动失败");
    }
  };

  const stopRecording = async () => {
    if (!recorder.current) return;
    try {
      const path = await recorder.current.stopRecorder();
      setRecording(false);
      setBusy(true);
      try {
        if (recordMode === "agent") {
          const out = await voiceAgent(
            { uri: path, name: `voice_agent_${Date.now()}.m4a`, type: "audio/mp4" }, setStage);
          setVoiceResult(out as {
            answer?: string; intent?: string; plan_id?: string | null;
            components?: UiComponentSpec[]; degraded?: boolean;
          });
        } else {
          const { text, pending } = await transcribeAudio(
            { uri: path, name: `visit_${Date.now()}.m4a`, type: "audio/mp4" }, setStage);
          if (pending) {
            setError(`转写挂起：${pending}`);
          } else if (text) {
            setRaw((prev) => (prev ? `${prev}\n${text}` : text));
          }
        }
      } finally {
        setBusy(false);
        setStage(null);
      }
    } catch (e) {
      setRecording(false);
      setBusy(false);
      setStage(null);
      setError(e instanceof Error ? e.message : "转写失败");
    }
  };

  const extraction = (result?.extraction ?? {}) as Record<string, unknown>;
  const evidence = (extraction.evidence ?? {}) as Record<string, string>;
  // 「AI 预填 + 人修正」(双端 1:1,Experience C2):AI 值预填可改,人工改的字段随 args_override 提交
  const [edited, setEdited] = useState<Record<string, string>>({});
  React.useEffect(() => { setEdited({}); }, [result?.action_id]);
  const editedCount = Object.keys(edited).length;

  return (
    <ScrollView style={styles.container} keyboardShouldPersistTaps="handled">
      {!result && (
        <>
          <EmptyState>把刚才的拜访/电话沟通用几句话描述出来，AI 自动生成线索（时间、金额、联系人自动结构化）。
            输出是提案卡，确认后才写入系统。也可拍照建档（名片/招标文件 → OCR）或录语音转纪要。</EmptyState>
          <View style={styles.mediaRow}>
            <TouchableOpacity style={styles.mediaBtn} onPress={() => pickPhoto(true)} disabled={busy}>
              <Text style={styles.mediaBtnText}>📷 拍照 OCR</Text>
            </TouchableOpacity>
            <TouchableOpacity style={styles.mediaBtn} onPress={() => pickPhoto(false)} disabled={busy}>
              <Text style={styles.mediaBtnText}>🖼 相册选图</Text>
            </TouchableOpacity>
            <TouchableOpacity
              style={[styles.mediaBtn, recording ? styles.recordingBtn : null]}
              onPress={() => (recording ? stopRecording() : startRecording("note"))}
              disabled={busy}>
              <Text style={styles.mediaBtnText}>{recording ? "⏹ 停止转写" : "🎙 语音纪要"}</Text>
            </TouchableOpacity>
            <TouchableOpacity
              style={styles.mediaBtn}
              onPress={() => startRecording("agent")}
              disabled={busy || recording}>
              <Text style={styles.mediaBtnText}>🧠 语音助手</Text>
            </TouchableOpacity>
          </View>
          {stage && <Text style={styles.stage}>{stage}</Text>}
          {voiceResult && (
            <View style={styles.voiceBox}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
                <AiBadge />
                <Text style={styles.meta}>意图 {voiceResult.intent ?? "chat"}{voiceResult.degraded ? " · 降级" : ""}</Text>
              </View>
              {voiceResult.answer ? <Text style={styles.voiceAnswer}>{voiceResult.answer}</Text> : null}
              <AiUiRenderer components={voiceResult.components} />
              {voiceResult.plan_id ? <Text style={styles.voicePlan}>已生成任务提案（Plan {voiceResult.plan_id}）</Text> : null}
            </View>
          )}
          <TextInput
            testID="ai-capture-input"
            style={[styles.input, { height: 120 }]}
            placeholder="例：今天下午拜访了杭州湾建设集团的王总，对接总部大楼幕墙项目，意向金额800万，客户关注工期，下一步发方案，电话13911112222（拍照/录音识别的文本自动填到这里）"
            value={raw}
            onChangeText={setRaw}
            multiline
          />
          {error && <Text style={styles.error}>{error}</Text>}
          <TouchableOpacity style={styles.button} onPress={capture} disabled={busy || raw.trim().length < 10}>
            <Text style={styles.buttonText}>{busy ? "大模型解析中（约 5-15 秒）…" : "🤖 AI 解析"}</Text>
          </TouchableOpacity>
        </>
      )}

      {result && (
        <>
          <View style={styles.metaCard}>
            <AiBadge />
            <Text style={styles.metaText}>
              解析完成：{result.tokens.in}/{result.tokens.out} tokens · {result.latency_ms}ms · 证据等级 {result.evidence_tier}
            </Text>
          </View>
          {FIELDS.map(([key, label]) => {
            const aiVal = extraction[key] == null || extraction[key] === "" ? "" : String(extraction[key]);
            const cur = edited[key] !== undefined ? edited[key] : aiVal;
            const isEdited = edited[key] !== undefined && edited[key] !== aiVal;
            const ev = evidence[key];
            return (
              <View key={key} style={styles.fieldRow}>
                <Text style={styles.fieldLabel}>{label}</Text>
                <View style={{ flex: 1 }}>
                  <TextInput
                    style={[styles.fieldInput, isEdited && { backgroundColor: "#fffbeb", borderColor: "#fcd34d" }]}
                    value={cur}
                    onChangeText={(v2) => setEdited({ ...edited, [key]: v2 })}
                  />
                  {isEdited ? (
                    <Text style={styles.evidence}>已人工修正(AI 原值:{aiVal || "-"})</Text>
                  ) : !!ev ? (
                    <Text style={styles.evidence}>「{String(ev)}」← 原文回指</Text>
                  ) : null}
                </View>
              </View>
            );
          })}
          {editedCount > 0 && (
            <Text style={styles.notice}>已人工修正 {editedCount} 个字段——修正字段随确认提交并留痕。</Text>
          )}
          {error && <Text style={styles.error}>{error}</Text>}
          <TouchableOpacity
            testID="establish-option"
            style={styles.establishRow}
            onPress={() => setEstablish(!establish)}
            disabled={busy}>
            <Text style={styles.establishCheck}>{establish ? "☑" : "☐"}</Text>
            <Text style={styles.establishText}>
              确认即立项：同步创建 客户 + 联系人 + 商机 三对象（同一事务；立项失败不吞线索成果）。
              不勾选则仅创建线索。
            </Text>
          </TouchableOpacity>
          <TouchableOpacity style={[styles.button, styles.confirm]} onPress={() => decide(true)} disabled={busy}>
            <Text style={styles.buttonText}>{busy ? "写入中…" : establish ? "✅ 确认并立项（四对象）" : "✅ 确认采纳（创建线索）"}</Text>
          </TouchableOpacity>
          <TouchableOpacity style={styles.rejectButton} onPress={() => decide(false)} disabled={busy}>
            <Text style={{ color: colors.mutedForeground, textAlign: "center" }}>拒绝采纳</Text>
          </TouchableOpacity>
        </>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  fieldInput: { flex: 1, borderWidth: 1, borderColor: extraColors.hairline, borderRadius: 8, paddingHorizontal: 8, paddingVertical: 6, fontSize: 13, color: extraColors.foregroundSoft },
  notice: { fontSize: 12, color: extraColors.warning, backgroundColor: "#fffbeb", borderRadius: 8, padding: 8, marginTop: 4 },
  establishRow: { flexDirection: "row", backgroundColor: "#eef2ff", borderRadius: 6, padding: 10, marginBottom: 8 },
  establishCheck: { color: "#4338ca", fontSize: 14, marginRight: 6 },
  establishText: { color: "#334155", fontSize: 12, flex: 1, lineHeight: 17 },
  container: { flex: 1, padding: 16, backgroundColor: extraColors.surfaceAlt },
  input: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 12, fontSize: 14, textAlignVertical: "top" },
  button: { backgroundColor: colors.primary, borderRadius: 10, padding: 14, alignItems: "center", marginBottom: 10 },
  confirm: { backgroundColor: extraColors.successSolid },
  buttonText: { color: extraColors.white, fontWeight: "600" },
  rejectButton: { padding: 12, alignItems: "center" },
  error: { color: colors.destructive, backgroundColor: "#fef2f2", padding: 8, borderRadius: 8, marginBottom: 10, fontSize: 13 },
  metaCard: { backgroundColor: "#eff6ff", borderRadius: 10, padding: 10, marginBottom: 10 },
  metaText: { fontSize: 12, color: colors.accentForeground },
  fieldRow: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 6, flexDirection: "row" },
  fieldLabel: { fontSize: 13, color: colors.mutedForeground, width: 90 },
  fieldValue: { fontSize: 13 },
  evidence: { fontSize: 11, color: extraColors.successSolid, marginTop: 2 },
  mediaRow: { flexDirection: "row", gap: 8, marginBottom: 10 },
  mediaBtn: { backgroundColor: extraColors.white, borderRadius: 10, borderWidth: 1, borderColor: extraColors.hairline, paddingVertical: 10, paddingHorizontal: 12, flex: 1, alignItems: "center" },
  mediaBtnText: { fontSize: 12, color: extraColors.foregroundSoft },
  recordingBtn: { backgroundColor: extraColors.dangerBg, borderColor: "#fca5a5" },
  stage: { fontSize: 12, color: colors.accentForeground, backgroundColor: "#eff6ff", borderRadius: 8, padding: 8, marginBottom: 10 },
  meta: { fontSize: 11, color: colors.mutedForeground },
  voiceBox: { backgroundColor: extraColors.white, borderRadius: 10, padding: 10, marginBottom: 10, gap: 6 },
  voiceAnswer: { fontSize: 13, color: colors.sidebarAccent, lineHeight: 19 },
  voicePlan: { fontSize: 12, color: "#4f46e5" },
});
