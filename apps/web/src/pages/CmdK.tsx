/** ⌘K 全局搜索（C-R10；P02 问一问统一入口——消费 B-R09 的 GET /ai/search）。
 * Shell 层挂全局 keydown；跨对象（线索/客户/商机/文档）Top-N + 权限闸在后端（无权对象不出现）。 */
import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { useNavigate } from "react-router-dom";

type SearchHit = { kind: string; id: string; title: string; snippet?: string; quote?: string };

export function CmdK() {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const nav = useNavigate();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((v) => !v);
      }
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (open) setTimeout(() => inputRef.current?.focus(), 50);
  }, [open]);

  // 300ms 防抖搜索（跨对象 + KB 合并；后端行级数据范围闸——无权对象不出现〔B-R09 验收〕）
  useEffect(() => {
    if (!open || q.trim().length < 2) {
      setHits([]);
      return;
    }
    const t = setTimeout(async () => {
      setBusy(true);
      setErr("");
      try {
        const r = await api.get<{ items: SearchHit[] }>(`/ai/gov/search?q=${encodeURIComponent(q.trim())}`);
        setHits(r.data?.items ?? []);
      } catch (e) {
        setErr(e instanceof Error ? e.message : "搜索失败");
      } finally {
        setBusy(false);
      }
    }, 300);
    return () => clearTimeout(t);
  }, [q, open]);

  const go = (h: SearchHit) => {
    setOpen(false);
    const by: Record<string, string> = {
      lead: "/leads", customer: "/customers", opportunity: "/board", doc: "/knowledge",
      kb: "/knowledge", contract: "/contracts", task: "/tasks",
    };
    nav(by[h.kind] ?? "/ask", { state: { highlight: h.id } });
  };

  if (!open) return null;
  return (
    <div data-testid="cmdk" className="fixed inset-0 z-50 bg-black/30 flex items-start justify-center pt-24" onClick={() => setOpen(false)}>
      <div className="w-[560px] max-w-[92vw] rounded-xl bg-white shadow-2xl border border-gray-200 overflow-hidden" onClick={(e) => e.stopPropagation()}>
        <input
          ref={inputRef}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="找线索 / 客户 / 项目 / 文档…（⌘K）"
          className="w-full px-4 py-3 text-sm outline-none border-b border-gray-100"
        />
        <div className="max-h-[420px] overflow-auto">
          {busy && <div className="px-4 py-3 text-xs text-gray-400">搜索中…</div>}
          {err && <div className="px-4 py-3 text-xs text-red-500">{err}</div>}
          {!busy && !err && q.trim().length >= 2 && hits.length === 0 && (
            <div className="px-4 py-3 text-xs text-gray-400">无结果——可到「问一问」用自然语言提问</div>
          )}
          {hits.map((h, i) => (
            <button key={i} onClick={() => go(h)} className="w-full text-left px-4 py-2.5 hover:bg-gray-50 border-b border-gray-50">
              <div className="flex items-center gap-2">
                <span className="px-1.5 py-0.5 rounded text-[10px] bg-gray-100 text-gray-500">{h.kind}</span>
                <span className="text-sm text-gray-800">{h.title}</span>
              </div>
              {h.quote && <div className="mt-0.5 text-xs text-gray-400 truncate">{h.snippet}</div>}
            </button>
          ))}
        </div>
        <div className="px-4 py-2 text-[10px] text-gray-300 border-t border-gray-100">Enter 选择 · Esc 关闭 · 行级权限内结果</div>
      </div>
    </div>
  );
}
