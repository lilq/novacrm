/** P41 数字员工名册 / P42 Agent 运行记录 / P45 AI 用量（I1 简版）。 */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";

interface Agent { id: string; name: string; status: string; skills?: string[]; tools?: string[]; endpoint?: string }
interface Run { id: string; agent_id: string; skill: string; skill_version: string; status: number; tokens_in: number; tokens_out: number; model: string; endpoint_id: string; latency_ms: number; first_token_ms: number; time: string }
interface Usage { day: string; calls: number; tokens_in: number; tokens_out: number }

export default function AiTeam() {
  const [tab, setTab] = useState<"agents" | "runs" | "usage">("agents");
  const agents = useQuery({ queryKey: ["ai-agents"], queryFn: () => api.get<Agent[]>("/ai/agents"), enabled: tab === "agents" });
  const runs = useQuery({ queryKey: ["ai-runs"], queryFn: () => api.get<Run[]>("/ai/runs"), enabled: tab === "runs" });
  const usage = useQuery({ queryKey: ["ai-usage"], queryFn: () => api.get<Usage[]>("/ai/usage"), enabled: tab === "usage" });

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">AI 团队（数字员工）</h2>
      <div className="flex gap-2">
        {[["agents", "数字员工名册（P41）"], ["runs", "Agent 运行记录（P42）"], ["usage", "AI 用量（P45）"]].map(([k, label]) => (
          <button key={k} onClick={() => setTab(k as typeof tab)} className={`px-3 py-1.5 text-sm rounded ${tab === k ? "bg-blue-600 text-white" : "bg-white border"}`}>{label}</button>
        ))}
      </div>
      {tab === "agents" && (
        <div className="grid grid-cols-3 gap-3">
          {(agents.data?.data ?? []).map((a) => (
            <div key={a.id} className={`bg-white rounded-lg shadow p-4 ${a.status === "active" ? "border-l-4 border-blue-500" : "opacity-60"}`}>
              <div className="flex justify-between items-center">
                <span className="font-medium">{a.name}</span>
                <span className={`text-xs px-2 py-0.5 rounded ${a.status === "active" ? "bg-blue-50 text-blue-600" : "bg-gray-100 text-gray-400"}`}>{a.status === "active" ? "在线" : "规划中"}</span>
              </div>
              <div className="text-xs text-gray-400 mt-1 font-mono">{a.id}</div>
              {a.skills && <div className="text-xs mt-2">技能：{a.skills.join("、")}</div>}
              {a.tools && <div className="text-xs text-gray-500">工具：{a.tools.join("、")}</div>}
              {a.endpoint && <div className="text-xs text-gray-400 mt-1">端点：{a.endpoint}</div>}
            </div>
          ))}
        </div>
      )}
      {tab === "runs" && (
        <div className="bg-white rounded-lg shadow overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500">
              <tr>
                <th className="text-left px-4 py-2.5">时间</th>
                <th className="text-left px-4 py-2.5">Agent</th>
                <th className="text-left px-4 py-2.5">Skill</th>
                <th className="text-left px-4 py-2.5">tokens (in/out)</th>
                <th className="text-left px-4 py-2.5">耗时</th>
                <th className="text-left px-4 py-2.5">端点</th>
              </tr>
            </thead>
            <tbody>
              {(runs.data?.data ?? []).map((r) => (
                <tr key={r.id} className="border-t hover:bg-gray-50">
                  <td className="px-4 py-2.5 text-gray-500 whitespace-nowrap">{fmtTime(r.time)}</td>
                  <td className="px-4 py-2.5">{r.agent_id}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{r.skill}@{r.skill_version}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{r.tokens_in} / {r.tokens_out}</td>
                  <td className="px-4 py-2.5">{r.latency_ms}ms{r.first_token_ms ? `（首字 ${r.first_token_ms}ms）` : ""}</td>
                  <td className="px-4 py-2.5 text-gray-400 text-xs">{r.endpoint_id}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!runs.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">暂无运行记录（用工作台的「AI 录入」跑一次）</div>}
        </div>
      )}
      {tab === "usage" && (
        <div className="bg-white rounded-lg shadow overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500">
              <tr>
                <th className="text-left px-4 py-2.5">日期</th>
                <th className="text-left px-4 py-2.5">调用次数</th>
                <th className="text-left px-4 py-2.5">tokens in</th>
                <th className="text-left px-4 py-2.5">tokens out</th>
              </tr>
            </thead>
            <tbody>
              {(usage.data?.data ?? []).map((u) => (
                <tr key={u.day} className="border-t">
                  <td className="px-4 py-2.5">{u.day}</td>
                  <td className="px-4 py-2.5">{u.calls}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{u.tokens_in}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{u.tokens_out}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!usage.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">近 7 天无 AI 调用</div>}
        </div>
      )}
    </div>
  );
}
