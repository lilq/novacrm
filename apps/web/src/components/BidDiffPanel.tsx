/** CC11 草稿逐词对比面板（投标分册）：调用 /ai/artifacts/diff 与 /diff/apply。
 * AI 草稿与上一正式版逐词对比，hunk 级拒绝后合成文本回填编辑区；保存仍走既有接口。 */
import { useState } from "react";
import { Button } from "@/components/ui";
import { api, ApiError } from "@/api/client";
import { DiffView } from "@/pages/aiui";
import type { DiffData } from "@/pages/aiui";

export function BidDiffPanel({ oldText, newText, onApply }: {
  oldText: string; newText: string; onApply: (text: string) => void;
}) {
  const [diff, setDiff] = useState<DiffData | null>(null);
  const [rejected, setRejected] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const compare = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await api.post<DiffData>("/ai/artifacts/diff",
        { old_text: oldText, new_text: newText });
      setDiff(r.data); setRejected([]);
    } catch (e) {
      setErr(e instanceof ApiError ? (e.code === "DIFF.DISABLED" ? "逐词对比未开启（ff_word_diff）" : e.message) : "对比失败");
    } finally { setBusy(false); }
  };
  const apply = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await api.post<{ text: string }>("/ai/artifacts/diff/apply",
        { old_text: oldText, new_text: newText, rejected_hunks: rejected });
      onApply(r.data.text);
      setDiff(null); setRejected([]);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "应用失败");
    } finally { setBusy(false); }
  };

  if (!newText.trim()) return null;
  return (
    <div className="mt-2 space-y-2">
      <Button className="rounded border px-2 py-1 text-xs hover:bg-secondary" disabled={busy}
        onClick={() => (diff ? (setDiff(null), setRejected([])) : void compare())}>
        {diff ? "收起逐词对比" : "逐词对比上一正式版"}
      </Button>
      {err && <div className="text-xs text-destructive">{err}</div>}
      {diff && (
        <>
          <DiffView data={diff} rejected={rejected} busy={busy}
            onToggle={(id) => setRejected((m) => m.includes(id) ? m.filter((x) => x !== id) : [...m, id])} />
          <div className="flex justify-end">
            <Button className="rounded bg-green-600 px-3 py-1 text-xs text-white disabled:opacity-50"
              disabled={busy} onClick={() => void apply()}>应用采纳结果</Button>
          </div>
        </>
      )}
    </div>
  );
}
