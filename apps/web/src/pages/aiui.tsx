/** 共享 AI 组件（C-R10）：AI 标识 / 降级提示 / 可撤销卡 / 引用与来源面板——双端 1:1 的 web 侧实现。
 * 口径（设计 v2.2 §6.9）：AI 生成内容 100% 带显式标识（不可自助关闭）；降级显式说明原因；
 * 可撤销卡 = 72h（24h–7d 租户配置）撤销窗口内的 L1 动作。 */
import { useState } from "react";

/** 「AI 生成」显式标识（§6.9 /〔R83〕：显式默认开且租户不可自助关闭——组件不提供关闭口）。 */
export function AiBadge({ className = "" }: { className?: string }) {
  return (
    <span
      data-ai-generated="true"
      className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[11px] font-medium bg-indigo-50 text-indigo-700 border border-indigo-200 ${className}`}
      title="本内容由 AI 生成（人工智能生成合成内容标识办法）"
    >
      ✦ AI 生成
    </span>
  );
}

/** 降级提示（ADR-033：不静默——说明原因并展示规则/模板结果仍在）。 */
export function DegradedNotice({ reason, fallbackNote }: { reason?: string | null; fallbackNote?: string }) {
  if (!reason && !fallbackNote) return null;
  return (
    <div data-degraded="true" className="flex items-start gap-2 px-3 py-2 rounded bg-amber-50 border border-amber-200 text-amber-800 text-xs">
      <span>⚠</span>
      <div>
        <div className="font-medium">AI 能力降级——以下为规则/模板结果，非模型产出</div>
        {reason && <div className="mt-0.5 opacity-80">原因：{reason}</div>}
        {fallbackNote && <div className="mt-0.5 opacity-80">{fallbackNote}</div>}
      </div>
    </div>
  );
}

/** 可撤销卡（L1 自动动作的 72h 撤销窗口；撤销走 POST /ai/gov/actions/{id}/undo）。 */
export function UndoCard({
  actionId, title, detail, deadline, onUndone,
}: { actionId: string; title: string; detail?: string; deadline?: string; onUndone?: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const undo = async () => {
    setBusy(true);
    setErr("");
    try {
      const { api } = await import("@/api/client");
      await api.post(`/ai/gov/actions/${actionId}/undo`, { confirm: true });
      onUndone?.();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "撤销失败");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div data-undo-card={actionId} className="px-3 py-2 rounded border border-gray-200 bg-white text-xs">
      <div className="flex items-center justify-between gap-2">
        <div className="font-medium text-gray-700">{title}</div>
        <button onClick={undo} disabled={busy} className="px-2 py-1 rounded border border-red-300 text-red-600 hover:bg-red-50 disabled:opacity-50">
          {busy ? "撤销中…" : "撤销"}
        </button>
      </div>
      {detail && <div className="mt-1 text-gray-500">{detail}</div>}
      {deadline && <div className="mt-0.5 text-gray-400">撤销窗口截止：{deadline}</div>}
      {err && <div className="mt-1 text-red-500">{err}</div>}
    </div>
  );
}

/** 引用 chips（逐字回指的 citations——点开看来源全文）。 */
export function CitationChips({ citations }: { citations: { quote?: string; source?: string; title?: string }[] }) {
  const [open, setOpen] = useState(false);
  if (!citations?.length) return null;
  return (
    <div data-citations className="mt-2 text-xs">
      <button onClick={() => setOpen(!open)} className="text-indigo-600 hover:underline">
        引用来源（{citations.length}）{open ? "▲" : "▼"}
      </button>
      {open && (
        <ul className="mt-1 space-y-1 border-l-2 border-indigo-200 pl-2">
          {citations.map((c, i) => (
            <li key={i} className="text-gray-600">
              「{(c.quote || "").slice(0, 60)}{(c.quote || "").length > 60 ? "…" : ""}」
              {(c.source || c.title) && <span className="text-gray-400"> —— {c.source || c.title}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** 来源面板（问数/画像的证据面：审计三件 SMQ+SQL+guard 或事实包键）。 */
export function SourcePanel({ rows }: { rows: { label: string; value: string; ok?: boolean }[] }) {
  const [open, setOpen] = useState(false);
  if (!rows?.length) return null;
  return (
    <div data-source-panel className="mt-2 text-xs">
      <button onClick={() => setOpen(!open)} className="text-gray-500 hover:underline">
        来源与判定（{rows.length}）{open ? "▲" : "▼"}
      </button>
      {open && (
        <div className="mt-1 space-y-1 rounded bg-gray-50 border border-gray-100 p-2">
          {rows.map((r, i) => (
            <div key={i} className="flex items-start gap-2">
              <span className={r.ok === false ? "text-red-500" : r.ok ? "text-green-600" : "text-gray-400"}>
                {r.ok === false ? "✕" : r.ok ? "✓" : "·"}
              </span>
              <span className="text-gray-500 shrink-0">{r.label}</span>
              <span className="text-gray-700 break-all font-mono">{r.value.slice(0, 160)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
