/** I6 移动端媒体链路（拍照 OCR / 语音纪要）：
 * 上传统一闸门（POST /files purpose=ocr_card|voice）→ file-worker 队列（OCR/ASR）→ 轮询结果。
 * 拍照照片服务端自动剥离 EXIF/GPS（TECH §1.2bis）；语音转写自托管、不可用挂起不外发云端〔D44〕。 */

import { api, ApiError } from "./client";

export interface FileMeta {
  id: string;
  scan_status?: string;
  quarantined?: boolean;
  ocr?: { status?: string; text?: string; low_confidence?: boolean } | null;
  asr?: { status?: string; reason?: string } | null;
  note?: Record<string, unknown> | null;
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** 上传文件（RN {uri,name,type} 三元组）→ 202 入队 → 轮询 scan_detail 直到终态（约 3s 步进，≤3 分钟）。 */
async function uploadAndProcess(
  file: { uri: string; name: string; type: string },
  purpose: "ocr_card" | "voice",
  kind: "ocr" | "asr",
  onStage?: (stage: string) => void,
): Promise<FileMeta> {
  onStage?.("上传中（安全闸门）…");
  const fd = new FormData();
  // RN 的 FormData 文件段必须是 {uri, name, type} 对象（浏览器 File 不适用于原生网络栈）
  fd.append("file", JSON.parse(JSON.stringify({ uri: file.uri, name: file.name, type: file.type })));
  fd.append("purpose", purpose);
  const up = await api.upload<{ file_id: string }>("/files", fd);
  onStage?.(kind === "ocr" ? "OCR 识别中…" : "转写队列中（自托管 ASR）…");
  if (kind === "ocr") {
    await api.post("/ai/ocr", { file_id: up.file_id });
  } else {
    await api.post("/ai/voice/transcribe", { file_id: up.file_id });
  }
  for (let i = 0; i < 60; i++) {
    await sleep(3000);
    const meta = await api.get<FileMeta>(`/files/${up.file_id}`);
    const node = kind === "ocr" ? meta.ocr : meta.asr;
    const status = node?.status;
    if (status === "done" || status === "failed" || status === "pending") return meta;
    if (kind === "asr" && meta.note) return meta;
  }
  throw new ApiError("COMMON.TIMEOUT", 0, undefined, "处理超时——请稍后在文件记录中查看结果");
}

/** 拍照/相册 → OCR 文本（拍照建档：文本回填 AI 录入输入框）。 */
export async function ocrPhoto(
  file: { uri: string; name: string; type: string },
  onStage?: (s: string) => void,
): Promise<{ text: string; lowConfidence: boolean }> {
  const meta = await uploadAndProcess(file, "ocr_card", "ocr", onStage);
  const text = meta.ocr?.text ?? "";
  if (!text) {
    throw new ApiError("OCR.EMPTY", 0, undefined,
      meta.ocr?.status === "failed" ? "OCR 失败——照片更清晰或光线充足后重试" : "未识别出文字");
  }
  return { text, lowConfidence: !!meta.ocr?.low_confidence };
}

/** 录音 → 语音助手（问答/建任务；服务端转写后走意图与只读/Plan）。 */
export async function voiceAgent(
  file: { uri: string; name: string; type: string },
  onStage?: (s: string) => void,
): Promise<{ answer?: string; intent?: string; plan_id?: string | null;
            components?: unknown[]; degraded?: boolean }> {
  onStage?.("上传录音…");
  const fd = new FormData();
  fd.append("file", JSON.parse(JSON.stringify({ uri: file.uri, name: file.name, type: file.type })));
  fd.append("purpose", "voice");
  const up = await api.upload<{ file_id: string }>("/files", fd);
  onStage?.("语音助手处理中（转写 → 意图 → 工具）…");
  return api.post("/ai/voice/agent", { file_id: up.file_id });
}

/** 录音 → 转写纪要（要点回填 AI 录入；同时服务端已落跟进时间线 + 建议任务）。 */
export async function transcribeAudio(
  file: { uri: string; name: string; type: string },
  onStage?: (s: string) => void,
): Promise<{ text: string; summary?: string; pending?: string }> {
  const meta = await uploadAndProcess(file, "voice", "asr", onStage);
  if (meta.asr?.status === "pending") {
    return { text: "", pending: meta.asr.reason ?? "ASR 不可用（已挂起，不外发云端；将自动重试）" };
  }
  const note = meta.note ?? {};
  const parts = [note.summary, ...(Array.isArray(note.points) ? note.points : [])].filter(Boolean);
  const text = parts.map(String).join("\n");
  if (!text) throw new ApiError("ASR.EMPTY", 0, undefined, "转写为空（静音或不支持的格式）");
  return { text, summary: note.summary ? String(note.summary) : undefined };
}
