/** P54 日志与回收站：审计日志（append-only）；回收站 I5 落逻辑删两态展示。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";

interface AuditLog {
  id: number; category: string; actor_type: number; actor_name: string | null; action: string;
  target_type: string | null; target_id: string | null; before: unknown; after: unknown; time: string;
}

interface RecycleItem { obj_type: string; obj_type_id: number; obj_id: string; title: string; code: string; deleted_at: string; expired: boolean }

export default function AuditLogs() {
  const { t } = useTranslation();
  const actorTypes = t("actorTypes", { returnObjects: true }) as string[];
  const [tab, setTab] = useState<"logs" | "recycle">("logs");
  const qc = useQueryClient();
  const logs = useQuery({ queryKey: ["audit-logs"], queryFn: () => api.get<AuditLog[]>("/audit/logs?page_size=100") });
  const recycle = useQuery({ queryKey: ["recycle"], queryFn: () => api.get<RecycleItem[]>("/recycle"), enabled: tab === "recycle" });
  const restore = useMutation({
    mutationFn: (item: RecycleItem) => api.post(`/recycle/${item.obj_type_id}/${item.obj_id}/restore`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["recycle"] }),
  });

  return (
    <div className="space-y-4">
      <div className="flex gap-2">
        <button onClick={() => setTab("logs")} className={`px-3 py-1.5 text-sm rounded ${tab === "logs" ? "bg-blue-600 text-white" : "bg-white border"}`}>{t("audit.logs")}</button>
        <button onClick={() => setTab("recycle")} className={`px-3 py-1.5 text-sm rounded ${tab === "recycle" ? "bg-blue-600 text-white" : "bg-white border"}`}>{t("audit.recycle")}</button>
      </div>
      {tab === "logs" ? (
        <div className="bg-white rounded-lg shadow overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500">
              <tr>
                <th className="text-left px-4 py-2.5">{t("audit.col.time")}</th>
                <th className="text-left px-4 py-2.5">{t("audit.col.category")}</th>
                <th className="text-left px-4 py-2.5">{t("audit.col.actor")}</th>
                <th className="text-left px-4 py-2.5">{t("audit.col.action")}</th>
                <th className="text-left px-4 py-2.5">{t("audit.col.target")}</th>
              </tr>
            </thead>
            <tbody>
              {(logs.data?.data ?? []).map((l) => (
                <tr key={l.id} className="border-t hover:bg-gray-50">
                  <td className="px-4 py-2.5 text-gray-500 whitespace-nowrap">{fmtTime(l.time)}</td>
                  <td className="px-4 py-2.5">{l.category}</td>
                  <td className="px-4 py-2.5">{l.actor_name} <span className="text-xs text-gray-400">({actorTypes[l.actor_type - 1] ?? l.actor_type})</span></td>
                  <td className="px-4 py-2.5 font-mono text-xs">{l.action}</td>
                  <td className="px-4 py-2.5 text-gray-500 font-mono text-xs">{l.target_type}#{(l.target_id ?? "").slice(-8)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!logs.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">{t("audit.noLogs")}</div>}
        </div>
      ) : (
        <div className="bg-white rounded-lg shadow">
          {(recycle.data?.data ?? []).map((it) => (
            <div key={`${it.obj_type}-${it.obj_id}`} className="flex items-center justify-between px-4 py-3 border-b last:border-0 text-sm">
              <div className="flex items-center gap-2">
                <span className="text-xs text-gray-400 uppercase">{it.obj_type}</span>
                <span>{it.title}</span>
                <span className="text-xs text-gray-400">{it.deleted_at?.slice(0, 10)}{it.expired && <span className="text-red-500 ml-1">已超 30 天</span>}</span>
              </div>
              <button onClick={() => restore.mutate(it)} className="text-sm border rounded px-3 py-1 hover:bg-gray-50">恢复</button>
            </div>
          ))}
          {!recycle.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">回收站为空（删除的数据在此保留 30 天可恢复）</div>}
        </div>
      )}
    </div>
  );
}
