/** P01 快捷 AI 录入：粘贴/拍照/语音 → 大模型结构化抽取（证据回指）→ 人确认写库。
 * I6 双端 1:1：图片走 /ai/ocr（EXIF 剥离 + RapidOCR），语音走 /ai/voice/transcribe（ff_asr 门控，
 * 自托管 ASR 不外发云端）；OCR 文本回填文本框进入同一 AI 录入链路（拍照建档）。 */
import { Button, Input, Textarea } from "@/components/ui";
import React, { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { aiCaptureSchema, type AiCaptureInput } from "@/lib/schemas";
import { AiBadge, AiUiRenderer, UiComponentSpec } from "./aiui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";

/** 503 KILL.RUNNING / LLM.UNAVAILABLE 等错误 → 优先展示后端 message，否则回退错误码。 */
function errMsg(e: unknown, fallback: string): string {
  if (e instanceof ApiError) {
    const msg = (e.detail as { detail?: { message?: string } } | undefined)?.detail?.message;
    return msg || `操作失败（${e.message}）`;
  }
  return fallback;
}

interface CaptureResult {
  action_id: string;
  run_id: string;
  status: string;
  extraction: Record<string, unknown>;
  endpoint: string;
  model: string;
  tokens: { in: number; out: number };
  latency_ms: number;
  evidence_tier: string;
}
interface FileMeta {
  id: string;
  scan_status?: string;
  quarantined?: boolean;
  ocr?: { status?: string; text?: string; low_confidence?: boolean } | null;
  asr?: { status?: string; reason?: string } | null;
  note?: Record<string, unknown> | null;
}

export default function AiCaptureDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  // 阶段 2 B 波：表单校验走 RHF + 共享 Zod schema（与 mobile、服务端 /ai/capture 同口径）
  const {
    register, handleSubmit, getValues, setValue,
    formState: { errors, isValid },
  } = useForm<AiCaptureInput>({
    resolver: zodResolver(aiCaptureSchema),
    mode: "onChange",
    defaultValues: { raw_text: "" },
  });
  /** OCR/ASR 回填：追加到正文并触发校验（不用受控 state，避免与 RHF 双写） */
  const appendRaw = (text: string) => {
    const prev = getValues("raw_text");
    setValue("raw_text", prev ? `${prev}\n${text}` : text, { shouldValidate: true });
  };
  const [result, setResult] = useState<CaptureResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null); // OCR/转写进行中提示
  const [establish, setEstablish] = useState(true); // C-R01：默认确认即立项（四对象落库）
  const [voiceResult, setVoiceResult] = useState<{
    answer?: string; intent?: string; plan_id?: string | null;
    components?: UiComponentSpec[]; degraded?: boolean;
  } | null>(null);

  const capture = useMutation({
    mutationFn: (values: AiCaptureInput) => api.post<CaptureResult>("/ai/capture", values),
    onSuccess: (d) => {
      setResult(d.data);
      setError(null);
    },
    onError: (e) => setError(errMsg(e, "解析失败")),
  });
  // C-R01 多对象智能建档：确认即立项——同一事务生成 客户+联系人+商机 三对象并回填链路
  const confirm = useMutation({
    mutationFn: (opts: { confirm: boolean; establish?: boolean; args_override?: Record<string, string> }) =>
      api.post<{ customer_id?: string; opportunity_id?: string; establish_error?: string }>(
        `/ai/actions/${result!.action_id}/confirm`, { confirm: opts.confirm, establish: opts.establish ?? false, args_override: opts.args_override }),
    onSuccess: (d) => {
      qc.invalidateQueries({ queryKey: ["leads"] });
      qc.invalidateQueries({ queryKey: ["ai-runs"] });
      qc.invalidateQueries({ queryKey: ["customers"] });
      if (d.data?.establish_error) setError(`线索已保存，但立项失败：${d.data.establish_error}`);
      else onClose();
    },
    onError: (e) => setError(e instanceof Error ? e.message : "操作失败"),
  });

  /** 轮询文件元数据直到 ocr/asr 终态（结果在 file-worker 落 scan_detail）。 */
  const pollFile = async (fileId: string, kind: "ocr" | "asr"): Promise<FileMeta> => {
    for (let i = 0; i < 60; i++) {
      await new Promise((r) => setTimeout(r, 3000));
      const meta = await api.get<FileMeta>(`/files/${fileId}`);
      const node = kind === "ocr" ? meta.data.ocr : meta.data.asr;
      const status = node?.status;
      if (status === "done" || status === "failed" || status === "pending") return meta.data;
      if (kind === "asr" && meta.data.note) return meta.data;
    }
    throw new ApiError("COMMON.TIMEOUT", 504, undefined, "处理超时，请稍后在文件记录中查看结果");
  };

  const onPickImage = async (file: File) => {
    setError(null);
    try {
      setBusy("上传照片（EXIF/GPS 剥离 → 安全闸门）…");
      const fd = new FormData();
      fd.append("purpose", "ocr_card");
      fd.append("file", file);
      const up = await api.upload<{ file_id: string }>("/files", fd);
      setBusy("OCR 识别中（名片/文件照片）…");
      await api.post("/ai/ocr", { file_id: up.file_id });
      const meta = await pollFile(up.file_id, "ocr");
      const text = meta.ocr?.text ?? "";
      if (!text) throw new ApiError("OCR.EMPTY", 422, undefined, "未识别出文字（照片更清晰或光线充足后重试）");
      appendRaw(text);
      setBusy(null);
      setError(meta.ocr?.low_confidence ? `OCR 置信较低——请核对下方文本后再解析` : null);
    } catch (e) {
      setBusy(null);
      setError(errMsg(e, "OCR 失败"));
    }
  };

  const onPickAudio = async (file: File) => {
    setError(null);
    try {
      setBusy("上传录音（安全闸门）…");
      const fd = new FormData();
      fd.append("purpose", "voice");
      fd.append("file", file);
      const up = await api.upload<{ file_id: string }>("/files", fd);
      setBusy("转写任务已入队（自托管 ASR，约 1-3 分钟）…");
      await api.post("/ai/voice/transcribe", { file_id: up.file_id });
      setBusy("转写与纪要生成中…");
      const meta = await pollFile(up.file_id, "asr");
      const note = meta.note ?? {};
      const parts = [note.summary, ...(Array.isArray(note.points) ? note.points : [])].filter(Boolean);
      const text = parts.join("\n") || "（转写为空）";
      appendRaw(text);
      setBusy(null);
      setError(meta.asr?.status === "pending" ? `转写挂起：${meta.asr.reason ?? "ASR 不可用"}（不外发云端；将自动重试）` : null);
    } catch (e) {
      setBusy(null);
      setError(errMsg(e, "语音转写失败"));
    }
  };

  // V3-P2-1：语音助手（直接问答/建任务，不进入结构化录入）
  const onVoiceAgent = async (file: File) => {
    setError(null);
    setBusy("上传录音 → 语音助手…");
    try {
      const fd = new FormData();
      fd.append("purpose", "voice");
      fd.append("file", file);
      const up = await api.upload<{ file_id: string }>("/files", fd);
      const out = await api.post<{
        answer?: string; intent?: string; plan_id?: string | null;
        components?: UiComponentSpec[]; degraded?: boolean;
      }>("/ai/voice/agent", { file_id: up.file_id });
      setVoiceResult(out.data);
    } catch (e) {
      setError(errMsg(e, "语音助手失败"));
    } finally {
      setBusy(null);
    }
  };

  const fields: [string, string][] = [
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
  const extraction = (result?.extraction ?? {}) as Record<string, unknown>;
  const evidence = (extraction.evidence ?? {}) as Record<string, string>;
  // 「AI 预填 + 人修正」（Experience C2）：AI 值预填可改；仅人工改过的字段随 args_override 提交
  const [edited, setEdited] = useState<Record<string, string>>({});
  React.useEffect(() => { setEdited({}); }, [result?.action_id]);
  const editedCount = Object.keys(edited).length;

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 overflow-auto" onClick={onClose}>
      <div className="bg-background rounded-lg p-6 w-[640px] my-8 space-y-3" onClick={(e) => e.stopPropagation()}>
        <h3 className="font-medium">🤖 AI 录入（粘贴 / 拍照 / 语音，大模型自动结构化）</h3>
        <div className="text-xs text-gray-400">
          模型：本地 Qwen3.8-27B（开发档）· 输出为提案卡，<b>你确认后才写入系统</b> · 证据逐字回指防幻觉
        </div>
        {!result && (
          <>
            <div className="flex gap-2 text-xs">
              <label className="border rounded px-2 py-1 cursor-pointer hover:bg-secondary">
                📷 名片/文件照片（拍照建档 → OCR）
                <Input type="file" className="hidden" accept="image/png,image/jpeg,application/pdf"
                  onChange={(e) => { const f = e.target.files?.[0]; if (f) void onPickImage(f); e.target.value = ""; }} />
              </label>
              <label className="border rounded px-2 py-1 cursor-pointer hover:bg-secondary">
                🎙 上传录音（拜访/会议 → 纪要）
                <Input type="file" className="hidden" accept="audio/wav,audio/x-wav,audio/mpeg,audio/mp4,audio/amr,.wav,.mp3,.m4a,.amr"
                  onChange={(e) => { const f = e.target.files?.[0]; if (f) void onPickAudio(f); e.target.value = ""; }} />
              </label>
              <label className="border rounded px-2 py-1 cursor-pointer hover:bg-secondary">
                🧠 语音助手（问答/建任务）
                <Input type="file" className="hidden" accept="audio/wav,audio/x-wav,audio/mpeg,audio/mp4,audio/amr,.wav,.mp3,.m4a,.amr"
                  onChange={(e) => { const f = e.target.files?.[0]; if (f) void onVoiceAgent(f); e.target.value = ""; }} />
              </label>
              {busy && <span className="text-primary self-center">{busy}</span>}
            </div>
            <Textarea
              rows={6}
              placeholder="例：今天下午去滨江产业园拜访了杭州湾建设集团的王总，对接总部大楼幕墙项目，意向金额800万，客户关注工期，下一步发正式方案，电话13911112222&#10;（名片照片 / 会议录音识别的文本会自动填到这里，可继续编辑）"
              {...register("raw_text")}
            />
            {errors.raw_text && <div className="text-xs text-destructive">{errors.raw_text.message}</div>}
            {voiceResult && (
              <div className="border rounded p-3 text-sm space-y-2 bg-indigo-50/30">
                <div className="flex items-center gap-2"><AiBadge />
                  <span className="text-xs text-gray-400">语音助手 · 意图 {voiceResult.intent ?? "chat"}</span>
                  {voiceResult.degraded && <span className="text-xs text-amber-700">降级</span>}
                </div>
                {voiceResult.answer && <div className="text-foreground">{voiceResult.answer}</div>}
                <AiUiRenderer components={voiceResult.components} />
                {voiceResult.plan_id && <div className="text-xs text-indigo-600">已生成任务提案（Plan {voiceResult.plan_id}），确认后创建。</div>}
              </div>
            )}
            {error && <div className="text-sm text-amber-700 bg-amber-50 rounded px-3 py-2">{error}</div>}
            <div className="flex justify-end gap-2">
              <Button onClick={onClose} className="px-4 py-1.5 text-sm border rounded">
                取消
              </Button>
              <Button
                disabled={!isValid || capture.isPending}
                onClick={() => void handleSubmit((values) => capture.mutate(values))()}
                className="px-4 py-1.5 text-sm disabled:opacity-50"
              >
                {capture.isPending ? "大模型解析中（约 5-15 秒）…" : "🤖 AI 解析"}
              </Button>
            </div>
          </>
        )}
        {result && (
          <>
            <div className="text-xs text-gray-400 bg-secondary rounded px-3 py-2 flex items-center gap-2">
              <AiBadge />
              大模型解析完成：{result.tokens.in}/{result.tokens.out} tokens · {result.latency_ms}ms · 端点 {result.endpoint} · 证据等级 {result.evidence_tier}
            </div>
            <div className="border rounded divide-y">
              {fields.map(([key, label]) => {
                const aiVal = extraction[key] == null || extraction[key] === "" ? "" : String(extraction[key]);
                const cur = edited[key] !== undefined ? edited[key] : aiVal;
                const isEdited = edited[key] !== undefined && edited[key] !== aiVal;
                const ev = evidence[key];
                return (
                  <div key={key} className="px-3 py-2 text-sm flex gap-2 items-start">
                    <span className="text-gray-400 w-28 shrink-0 pt-1.5">{label}</span>
                    <div className="flex-1">
                      <Input
                        className={`w-full border rounded px-2 py-1.5 text-sm ${isEdited ? "border-amber-300 bg-amber-50" : "border-border"}`}
                        value={cur}
                        onChange={(e) => setEdited({ ...edited, [key]: e.target.value })}
                      />
                      {isEdited && <span className="block text-xs text-amber-600 mt-0.5">已人工修正（AI 原值：{aiVal || "-"}）</span>}
                      {!isEdited && ev && <span className="block text-xs text-green-600 mt-0.5">「{ev}」← 原文回指</span>}
                    </div>
                  </div>
                );
              })}
            </div>
            {editedCount > 0 && (
              <div className="text-xs text-amber-700 bg-amber-50 rounded px-3 py-2">
                已人工修正 {editedCount} 个字段——修正字段随确认提交并留痕（不再要求原文回指，由验收人负责）。
              </div>
            )}
            {error && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{error}</div>}
            <label data-testid="establish-option" className="flex items-start gap-2 text-xs text-muted-foreground bg-blue-50 border border-blue-100 rounded px-3 py-2 cursor-pointer">
              <Input type="checkbox" checked={establish} onChange={(e) => setEstablish(e.target.checked)} className="mt-0.5" />
              <span>
                <b>确认即立项</b>：同步创建 客户 + 联系人 + 商机 三对象（同一事务；立项校验失败不吞线索成果）。
                不勾选则仅创建线索，后续可在线索详情手动立项。
              </span>
            </label>
            <div className="text-xs text-muted-foreground">确认后将创建线索（含联系人与意向金额），跟进内容写入时间线。</div>
            <div className="flex justify-end gap-2">
              <Button onClick={() => confirm.mutate({ confirm: false })} disabled={confirm.isPending} className="px-4 py-1.5 text-sm border rounded">
                拒绝采纳
              </Button>
              <Button
                onClick={() => {
                  const override: Record<string, string> = {};
                  for (const [key] of fields) {
                    if (edited[key] !== undefined && edited[key] !== String(extraction[key] ?? "")) override[key] = edited[key];
                  }
                  confirm.mutate({ confirm: true, establish, args_override: Object.keys(override).length ? override : undefined });
                }}
                disabled={confirm.isPending}
                className="px-4 py-1.5 text-sm bg-green-600 text-white rounded disabled:opacity-50"
              >
                {confirm.isPending ? "写入中…" : establish ? "✅ 确认并立项（四对象）" : "✅ 确认采纳（创建线索）"}
              </Button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
