/** P12 商机看板（I2 基础版）：按阶段分组 + HTML5 拖拽推进（仅进行中商机，终态不进看板）。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { useTranslation } from "react-i18next";

interface Stage { id: number; code: string; name: string; rate: number; is_terminal: boolean; end_type: number | null }
interface Opp { id: number; project_name: string; customer_id: number; stage_code: string | null; estimate_amount: number | null; end_type: number | null; owner_user_id: number | null }

export default function OpportunityBoard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [dragId, setDragId] = useState<number | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const stages = useQuery({ queryKey: ["stages"], queryFn: () => api.get<Stage[]>("/fields-flow/stages") });
  const opps = useQuery({ queryKey: ["opps-board"], queryFn: () => api.get<Opp[]>("/opportunities?page_size=500") });

  const advance = useMutation({
    mutationFn: ({ id, stage }: { id: number; stage: string }) => api.post(`/opportunities/${id}/stage`, { stage_code: stage }),
    onSuccess: () => { setMsg(null); qc.invalidateQueries({ queryKey: ["opps-board"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? `阶段推进失败：${e.message}` : "阶段推进失败"),
  });

  const cards = (opps.data?.data ?? []).filter((o) => o.end_type == null); // 终态不进看板
  const cols = (stages.data?.data ?? []).filter((s) => !s.is_terminal); // 终态列由「商机终态」操作承载

  const drop = (stage: string) => {
    if (dragId == null) return;
    const card = cards.find((c) => c.id === dragId);
    if (card && card.stage_code !== stage) advance.mutate({ id: dragId, stage });
    setDragId(null);
  };

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">{t("board.title")}</h2>
      {msg && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{msg}</div>}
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
    </div>
  );
}
