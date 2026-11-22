/** P12 商机看板：阶段分组 + 拖拽推进。推进受阶段准入闸门约束（缺业务要素 → 当场补全后重推进）。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { useTranslation } from "react-i18next";

interface Stage { id: number; code: string; name: string; rate: number; is_terminal: boolean; end_type: number | null }
interface Opp { id: number; project_name: string; customer_id: number; stage_code: string | null; estimate_amount: number | null; end_type: number | null; owner_user_id: number | null }
interface MissingItem { field: string; label: string; type: string; options?: number[] }

/** 阶段准入闸门拦截后的「进阶补全」弹窗：当场补齐缺失要素 → 自动重推进。 */
function GateModal({ opp, stage, stageName, missing, onDone, onClose }: {
  opp: Opp; stage: string; stageName: string; missing: MissingItem[];
  onDone: () => void; onClose: () => void;
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: async () => {
      const payload: Record<string, unknown> = {};
      for (const m of missing) {
        const v = values[m.field];
        if (m.type === "select") payload[m.field] = v ? Number(v) : null;
        else if (m.type === "prerequisite") continue;
        else payload[m.field] = v || null;
      }
      await api.patch(`/opportunities/${opp.id}`, payload);
      await api.post(`/opportunities/${opp.id}/stage`, { stage_code: stage });
    },
    onSuccess: () => { onDone(); },
    onError: (e) => setErr(e instanceof Error ? e.message : "保存失败"),
  });

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-white rounded-lg p-6 w-[460px] space-y-3" onClick={(e) => e.stopPropagation()}>
        <h3 className="font-medium text-sm">进阶「{stageName || stage}」需先补全业务要素 — {opp.project_name}</h3>
        {missing.filter((m) => m.type !== "prerequisite").map((m) => (
          <div key={m.field}>
            <label className="text-xs text-gray-500 block mb-1">{m.label} *</label>
            {m.type === "select" ? (
              <select
                className="w-full border rounded px-3 py-2 text-sm"
                value={values[m.field] ?? ""}
                onChange={(e) => setValues({ ...values, [m.field]: e.target.value })}
              >
                <option value="">请选择</option>
                {(m.options ?? []).map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            ) : (
              <input
                className="w-full border rounded px-3 py-2 text-sm"
                type={m.type === "datetime" ? "datetime-local" : m.type === "date" ? "date" : "text"}
                value={values[m.field] ?? ""}
                onChange={(e) => setValues({ ...values, [m.field]: e.target.value })}
              />
            )}
          </div>
        ))}
        {missing.some((m) => m.type === "prerequisite") && (
          <div className="text-xs text-amber-700 bg-amber-50 rounded px-3 py-2">
            {missing.find((m) => m.type === "prerequisite")?.label}
          </div>
        )}
        {err && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{err}</div>}
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-1.5 text-sm border rounded">取消</button>
          <button
            disabled={save.isPending}
            onClick={() => save.mutate()}
            className="px-4 py-1.5 text-sm bg-blue-600 text-white rounded disabled:opacity-50"
          >
            {save.isPending ? "保存中…" : "补全并推进"}
          </button>
        </div>
      </div>
    </div>
  );
}

export default function OpportunityBoard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [dragId, setDragId] = useState<number | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [gate, setGate] = useState<{ opp: Opp; stage: string; missing: MissingItem[] } | null>(null);

  const stages = useQuery({ queryKey: ["stages"], queryFn: () => api.get<Stage[]>("/fields-flow/stages") });
  const opps = useQuery({ queryKey: ["opps-board"], queryFn: () => api.get<Opp[]>("/opportunities?page_size=500") });
  const stageName = (stages.data?.data ?? []).find((s) => s.code === gate?.stage)?.name ?? gate?.stage ?? "";

  const advance = useMutation({
    mutationFn: ({ id, stage }: { id: number; stage: string; card: Opp }) => api.post(`/opportunities/${id}/stage`, { stage_code: stage }),
    onSuccess: () => { setMsg(null); setGate(null); qc.invalidateQueries({ queryKey: ["opps-board"] }); },
    onError: (e, variables) => {
      if (e instanceof ApiError) {
        const detail = (e.detail as { detail?: { missing?: MissingItem[]; errors?: string[] } } | undefined)?.detail;
        if (e.code === "STAGE.GATE_NOT_PASSED" && detail?.missing?.length) {
          // 用 variables.card（drop 时 dragId 已被清空，不能回查 state）
          setGate({ opp: variables.card, stage: variables.stage, missing: detail.missing });
          setMsg(null);
          return;
        }
        setMsg(`阶段推进失败：${detail?.errors?.[0] ?? e.message}`);
      } else setMsg("阶段推进失败");
    },
  });

  const drop = (stage: string) => {
    if (dragId == null) return;
    const card = (opps.data?.data ?? []).find((c) => c.id === dragId);
    if (card && card.stage_code !== stage) {
      advance.mutate({ id: dragId, stage, card });
    }
    setDragId(null);
  };

  const cards = (opps.data?.data ?? []).filter((o) => o.end_type == null); // 终态不进看板
  const cols = (stages.data?.data ?? []).filter((s) => !s.is_terminal); // 终态列由「商机终态」操作承载

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">{t("board.title")}</h2>
      {msg && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{msg}</div>}
      <div className="text-xs text-gray-400">{t("board.gateHint")}</div>
      <div className="flex gap-3 overflow-x-auto pb-2">
        {cols.map((s) => {
          const list = cards.filter((c) => c.stage_code === s.code);
          return (
            <div
              key={s.code}
              className="w-60 shrink-0 bg-gray-100 rounded-lg p-2"
              onDragOver={(e) => e.preventDefault()}
              onDrop={() => drop(s.code)}
            >
              <div className="flex items-center justify-between px-2 py-1.5 text-sm font-medium text-gray-600">
                <span>{s.name}</span>
                <span className="text-xs bg-white rounded px-1.5 py-0.5 text-gray-500">{list.length}</span>
              </div>
              <div className="space-y-2 mt-1 min-h-24">
                {list.map((c) => (
                  <div
                    key={c.id}
                    draggable
                    onDragStart={() => setDragId(c.id)}
                    className="bg-white rounded shadow-sm px-3 py-2 text-sm cursor-grab active:cursor-grabbing hover:shadow"
                  >
                    <div className="font-medium truncate">{c.project_name}</div>
                    <div className="text-xs text-gray-400 mt-0.5">
                      {c.estimate_amount != null ? `${Number(c.estimate_amount).toLocaleString()} 元` : t("board.noAmount")}
                    </div>
                  </div>
                ))}
                {!list.length && <div className="text-xs text-gray-300 text-center py-4">{t("board.emptyCol")}</div>}
              </div>
            </div>
          );
        })}
        {!stages.isLoading && !cols.length && (
          <div className="text-sm text-gray-400">{t("board.noTemplate")}</div>
        )}
      </div>
      {gate && (
        <GateModal
          opp={gate.opp}
          stage={gate.stage}
          stageName={stageName}
          missing={gate.missing}
          onDone={() => { setGate(null); qc.invalidateQueries({ queryKey: ["opps-board"] }); }}
          onClose={() => setGate(null)}
        />
      )}
    </div>
  );
}
