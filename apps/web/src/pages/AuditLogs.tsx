/** P54 日志与回收站：审计日志（append-only）；回收站 I5 落逻辑删两态展示。 */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";

interface AuditLog {
  id: number; category: string; actor_type: number; actor_name: string | null; action: string;
  target_type: string | null; target_id: string | null; before: unknown; after: unknown; time: string;
}
const ACTOR_TYPES = ["人工", "AI-Agent", "规则引擎", "系统代理", "集成"];

export default function AuditLogs() {
  const [tab, setTab] = useState<"logs" | "recycle">("logs");
  const logs = useQuery({ queryKey: ["audit-logs"], queryFn: () => api.get<AuditLog[]>("/audit/logs?page_size=100") });

  return (
    <div className="space-y-4">
      <div className="flex gap-2">
        <button onClick={() => setTab("logs")} className={`px-3 py-1.5 text-sm rounded ${tab === "logs" ? "bg-blue-600 text-white" : "bg-white border"}`}>操作日志</button>
        <button onClick={() => setTab("recycle")} className={`px-3 py-1.5 text-sm rounded ${tab === "recycle" ? "bg-blue-600 text-white" : "bg-white border"}`}>回收站（30 天可恢复）</button>
      </div>
      {tab === "logs" ? (
        <div className="bg-white rounded-lg shadow overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500">
              <tr>
                <th className="text-left px-4 py-2.5">时间</th>
                <th className="text-left px-4 py-2.5">类别</th>
                <th className="text-left px-4 py-2.5">操作者</th>
                <th className="text-left px-4 py-2.5">动作</th>
                <th className="text-left px-4 py-2.5">对象</th>
              </tr>
            </thead>
            <tbody>
              {(logs.data?.data ?? []).map((l) => (
                <tr key={l.id} className="border-t hover:bg-gray-50">
                  <td className="px-4 py-2.5 text-gray-500 whitespace-nowrap">{l.time?.slice(0, 19).replace("T", " ")}</td>
                  <td className="px-4 py-2.5">{l.category}</td>
                  <td className="px-4 py-2.5">{l.actor_name} <span className="text-xs text-gray-400">({ACTOR_TYPES[l.actor_type - 1] ?? l.actor_type})</span></td>
                  <td className="px-4 py-2.5 font-mono text-xs">{l.action}</td>
                  <td className="px-4 py-2.5 text-gray-500 font-mono text-xs">{l.target_type}#{(l.target_id ?? "").slice(-8)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!logs.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">暂无日志</div>}
        </div>
      ) : (
        <div className="bg-white rounded-lg shadow p-8 text-sm text-gray-400 text-center">
          回收站随逻辑删数据展示（archive_state=1 可恢复 30 天 → 封存只读）；I0 尚无删除操作数据。
        </div>
      )}
    </div>
  );
}
