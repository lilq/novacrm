/** P01 快捷 AI 录入：粘贴拜访/沟通文本 → 大模型结构化抽取（证据回指）→ 人确认写库。 */
import { useState } from "react";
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

export default function AiCaptureDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [raw, setRaw] = useState("");
  const [result, setResult] = useState<CaptureResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const capture = useMutation({
    mutationFn: () => api.post<CaptureResult>("/ai/capture", { raw_text: raw }),
    onSuccess: (d) => {
      setResult(d.data);
      setError(null);
    },
    onError: (e) => setError(errMsg(e, "解析失败")),
  });
  const confirm = useMutation({
    mutationFn: (confirm: boolean) => api.post(`/ai/actions/${result!.action_id}/confirm`, { confirm }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["leads"] });
      qc.invalidateQueries({ queryKey: ["ai-runs"] });
      onClose();
    },
    onError: (e) => setError(e instanceof Error ? e.message : "操作失败"),
  });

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

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 overflow-auto" onClick={onClose}>
      <div className="bg-white rounded-lg p-6 w-[640px] my-8 space-y-3" onClick={(e) => e.stopPropagation()}>
        <h3 className="font-medium">🤖 AI 录入（粘贴拜访/沟通记录，大模型自动结构化）</h3>
        <div className="text-xs text-gray-400">
          模型：本地 Qwen3.8-27B（开发档）· 输出为提案卡，<b>你确认后才写入系统</b> · 证据逐字回指防幻觉
        </div>
        {!result && (
          <>
            <textarea
              className="w-full border rounded px-3 py-2 text-sm"
              rows={6}
              placeholder="例：今天下午去滨江产业园拜访了杭州湾建设集团的王总，对接总部大楼幕墙项目，意向金额800万，客户关注工期，下一步发正式方案，电话13911112222"
              value={raw}
              onChange={(e) => setRaw(e.target.value)}
            />
            {error && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{error}</div>}
            <div className="flex justify-end gap-2">
              <button onClick={onClose} className="px-4 py-1.5 text-sm border rounded">
                取消
              </button>
              <button
                disabled={raw.length < 10 || capture.isPending}
                onClick={() => capture.mutate()}
                className="px-4 py-1.5 text-sm bg-blue-600 text-white rounded disabled:opacity-50"
              >
                {capture.isPending ? "大模型解析中（约 5-15 秒）…" : "🤖 AI 解析"}
              </button>
            </div>
          </>
        )}
        {result && (
          <>
            <div className="text-xs text-gray-400 bg-gray-50 rounded px-3 py-2">
              大模型解析完成：{result.tokens.in}/{result.tokens.out} tokens · {result.latency_ms}ms · 端点 {result.endpoint} · 证据等级 {result.evidence_tier}
            </div>
            <div className="border rounded divide-y">
              {fields.map(([key, label]) => {
                const v = extraction[key];
                const ev = evidence[key];
                return (
                  <div key={key} className="px-3 py-2 text-sm flex gap-2">
                    <span className="text-gray-400 w-28 shrink-0">{label}</span>
                    <span className="flex-1">
                      {v == null || v === "" ? "-" : String(v)}
                      {ev && <span className="block text-xs text-green-600 mt-0.5">「{ev}」← 原文回指</span>}
                    </span>
                  </div>
                );
              })}
            </div>
            {error && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{error}</div>}
            <div className="text-xs text-gray-500">确认后将自动创建线索（含联系人与意向金额），跟进内容写入时间线。</div>
            <div className="flex justify-end gap-2">
              <button onClick={() => confirm.mutate(false)} disabled={confirm.isPending} className="px-4 py-1.5 text-sm border rounded">
                拒绝采纳
              </button>
              <button
                onClick={() => confirm.mutate(true)}
                disabled={confirm.isPending}
                className="px-4 py-1.5 text-sm bg-green-600 text-white rounded disabled:opacity-50"
              >
                {confirm.isPending ? "写入中…" : "✅ 确认采纳（创建线索）"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
