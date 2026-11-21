/** P54 日志与回收站：审计日志（append-only）；回收站 I5 落逻辑删两态展示。 */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";

interface AuditLog {
  id: number; category: string; actor_type: number; actor_name: string | null; action: string;
  target_type: string | null; target_id: string | null; before: unknown; after: unknown; time: string;
}

export default function AuditLogs() {
  const { t } = useTranslation();
  const actorTypes = t("actorTypes", { returnObjects: true }) as string[];
  const [tab, setTab] = useState<"logs" | "recycle">("logs");
  const logs = useQuery({ queryKey: ["audit-logs"], queryFn: () => api.get<AuditLog[]>("/audit/logs?page_size=100") });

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
        <div className="bg-white rounded-lg shadow p-8 text-sm text-gray-400 text-center">
          {t("audit.recycleEmpty")}
        </div>
      )}
    </div>
  );
}
