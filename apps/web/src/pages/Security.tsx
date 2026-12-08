/** 安全态势（AI_SECURITY §8.2/§5.3）：安全事件、出域台账、运行摘要——租户管理员可见。 */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";

interface Posture {
  open_events: number; events_24h: number; egress_24h: number;
  active_waivers: number; sla_overdue_30m: number;
}
interface SecEvent {
  id: string; severity: string; category: string; title: string; status: string;
  source: string; detected_at: string; notified_at: string | null; actor_name: string | null;
}
interface Egress {
  id: string; actor_name: string | null; action: string; object_type: string;
  object_id: string | null; row_count: number; destination: string;
  labeling_applied: boolean; time: string;
}
interface Waiver {
  id: string; artifact_type: string; contract_ref: string; status: number;
  effective_from: string | null; effective_to: string | null; note: string | null;
}
interface KeyRow {
  id: string; purpose: string; key_ref: string; owner_role: string;
  status: string; last_rotated: string | null; rotate_before: string | null;
}

const SEV_STYLE: Record<string, string> = {
  "SEC-P0": "bg-red-100 text-red-700",
  "SEC-P1": "bg-orange-100 text-orange-700",
  "SEC-P2": "bg-yellow-100 text-yellow-700",
};

export default function Security() {
  const qc = useQueryClient();
  const [tab, setTab] = useState<"events" | "egress">("events");
  const [form, setForm] = useState({ severity: "SEC-P2", category: "manual", title: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const posture = useQuery({ queryKey: ["sec-posture"], queryFn: () => api.get<Posture>("/security/posture"), retry: false });
  const events = useQuery({
    queryKey: ["sec-events"], retry: false,
    queryFn: () => api.get<{ items: SecEvent[]; by_severity: Record<string, number> }>("/security/events?limit=100"),
  });
  const egress = useQuery({
    queryKey: ["sec-egress"], retry: false,
    queryFn: () => api.get<{ items: Egress[]; thresholds: { objects: number; rows: number } }>("/security/egress?limit=100"),
  });
  const waivers = useQuery({
    queryKey: ["sec-waivers"], retry: false,
    queryFn: () => api.get<Waiver[]>("/security/waivers"),
  });
  const keys = useQuery({
    queryKey: ["sec-keys"], retry: false,
    queryFn: () => api.get<KeyRow[]>("/security/keys"),
  });
  const report = useMutation({
    mutationFn: () => api.post("/security/events", { ...form, detail: {} }),
    onSuccess: () => {
      setMsg("安全事件已上报并进入台账");
      setForm({ severity: "SEC-P2", category: "manual", title: "" });
      void qc.invalidateQueries({ queryKey: ["sec-events"] });
      void qc.invalidateQueries({ queryKey: ["sec-posture"] });
    },
    onError: (e) => setErr(e instanceof ApiError ? e.message : "上报失败"),
  });

  const denied = posture.error instanceof ApiError && posture.error.status === 403;

  return (
    <div className="space-y-4">
      <div className="text-sm text-gray-500">安全事件按 SEC-P0/P1/P2 分级；SEC-P0/P1 需 30 分钟内响应。出域台账记录谁、什么、多少、去向与标识状态。</div>
      {denied && <div className="bg-red-50 text-red-700 rounded px-4 py-3 text-sm">仅租户管理员可查看安全态势。</div>}
      {msg && <div className="bg-green-50 text-green-700 rounded px-4 py-3 text-sm">{msg}</div>}
      {err && <div className="bg-red-50 text-red-700 rounded px-4 py-3 text-sm">{err}</div>}

      <div className="grid grid-cols-5 gap-3">
        {[
          ["未关闭事件", posture.data?.data.open_events],
          ["24h 事件", posture.data?.data.events_24h],
          ["24h 出域", posture.data?.data.egress_24h],
          ["生效豁免", posture.data?.data.active_waivers],
          ["P0/P1 响应逾期", posture.data?.data.sla_overdue_30m],
        ].map(([label, value]) => (
          <div key={String(label)} className="bg-white rounded-lg shadow p-4">
            <div className="text-xs text-gray-500">{label}</div>
            <div className="text-2xl font-semibold mt-1">{value ?? "-"}</div>
          </div>
        ))}
      </div>

      <div className="bg-white rounded-lg shadow p-4">
        <div className="text-sm font-medium mb-2">上报安全事件</div>
        <div className="flex gap-2">
          <select className="border rounded px-2 py-1.5 text-sm" value={form.severity}
                  onChange={(e) => setForm({ ...form, severity: e.target.value })}>
            <option value="SEC-P0">SEC-P0（跨租户/凭证泄露）</option>
            <option value="SEC-P1">SEC-P1（越权证据/密钥疑似）</option>
            <option value="SEC-P2">SEC-P2（拦截尝试/设备丢失）</option>
          </select>
          <input className="border rounded px-3 py-1.5 text-sm w-48" placeholder="分类（如 phishing）"
                 value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} />
          <input className="border rounded px-3 py-1.5 text-sm flex-1" placeholder="事件标题"
                 value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
          <button className="bg-blue-600 text-white rounded px-4 text-sm disabled:opacity-50"
                  disabled={form.title.trim().length < 2 || report.isPending} onClick={() => report.mutate()}>
            上报
          </button>
        </div>
      </div>

      <div className="flex gap-2">
        <button onClick={() => setTab("events")} className={`px-3 py-1.5 text-sm rounded ${tab === "events" ? "bg-blue-600 text-white" : "bg-white border"}`}>安全事件</button>
        <button onClick={() => setTab("egress")} className={`px-3 py-1.5 text-sm rounded ${tab === "egress" ? "bg-blue-600 text-white" : "bg-white border"}`}>数据出域</button>
      </div>

      {tab === "events" ? (
        <div className="bg-white rounded-lg shadow overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500"><tr>
              <th className="text-left px-4 py-2.5">等级</th>
              <th className="text-left px-4 py-2.5">分类</th>
              <th className="text-left px-4 py-2.5">标题</th>
              <th className="text-left px-4 py-2.5">来源</th>
              <th className="text-left px-4 py-2.5">状态</th>
              <th className="text-left px-4 py-2.5">时间</th>
            </tr></thead>
            <tbody>
              {(events.data?.data.items ?? []).map((ev) => (
                <tr key={ev.id} className="border-t hover:bg-gray-50">
                  <td className="px-4 py-2.5"><span className={`text-xs px-2 py-0.5 rounded ${SEV_STYLE[ev.severity] ?? "bg-gray-100"}`}>{ev.severity}</span></td>
                  <td className="px-4 py-2.5 font-mono text-xs">{ev.category}</td>
                  <td className="px-4 py-2.5">{ev.title}</td>
                  <td className="px-4 py-2.5 text-gray-500">{ev.source}</td>
                  <td className="px-4 py-2.5">{ev.status}</td>
                  <td className="px-4 py-2.5 text-gray-500 whitespace-nowrap">{fmtTime(ev.detected_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!events.data?.data.items?.length && <div className="p-8 text-sm text-gray-400 text-center">暂无安全事件</div>}
        </div>
      ) : (
        <div className="bg-white rounded-lg shadow overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500"><tr>
              <th className="text-left px-4 py-2.5">时间</th>
              <th className="text-left px-4 py-2.5">操作人</th>
              <th className="text-left px-4 py-2.5">动作</th>
              <th className="text-left px-4 py-2.5">对象</th>
              <th className="text-left px-4 py-2.5">行数</th>
              <th className="text-left px-4 py-2.5">去向</th>
              <th className="text-left px-4 py-2.5">标识</th>
            </tr></thead>
            <tbody>
              {(egress.data?.data.items ?? []).map((r) => (
                <tr key={r.id} className="border-t hover:bg-gray-50">
                  <td className="px-4 py-2.5 text-gray-500 whitespace-nowrap">{fmtTime(r.time)}</td>
                  <td className="px-4 py-2.5">{r.actor_name ?? "-"}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{r.action}</td>
                  <td className="px-4 py-2.5 text-gray-500">{r.object_type}#{r.object_id ?? "-"}</td>
                  <td className="px-4 py-2.5">{r.row_count}</td>
                  <td className="px-4 py-2.5">{r.destination}</td>
                  <td className="px-4 py-2.5">{r.labeling_applied ? "已标识" : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!egress.data?.data.items?.length && <div className="p-8 text-sm text-gray-400 text-center">暂无出域记录</div>}
        </div>
      )}

      {(waivers.data?.data?.length ?? 0) > 0 && (
        <div className="bg-white rounded-lg shadow overflow-hidden">
          <div className="px-4 py-3 text-sm font-medium border-b">生成内容标识豁免（平台双人登记，租户不可自助关闭）</div>
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500"><tr>
              <th className="text-left px-4 py-2.5">产物类型</th>
              <th className="text-left px-4 py-2.5">合同依据</th>
              <th className="text-left px-4 py-2.5">状态</th>
              <th className="text-left px-4 py-2.5">有效期</th>
            </tr></thead>
            <tbody>
              {(waivers.data?.data ?? []).map((w) => (
                <tr key={w.id} className="border-t">
                  <td className="px-4 py-2.5">{w.artifact_type}</td>
                  <td className="px-4 py-2.5 text-gray-500">{w.contract_ref}</td>
                  <td className="px-4 py-2.5">{w.status === 1 ? "生效" : w.status === 0 ? "待确认" : "已撤销/过期"}</td>
                  <td className="px-4 py-2.5 text-gray-500">
                    {w.effective_from ? fmtTime(w.effective_from) : "-"} ~ {w.effective_to ? fmtTime(w.effective_to) : "永久（不允许）"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {(keys.data?.data?.length ?? 0) > 0 && (
        <div className="bg-white rounded-lg shadow overflow-hidden">
          <div className="px-4 py-3 text-sm font-medium border-b">密钥登记（平台运营）</div>
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500"><tr>
              <th className="text-left px-4 py-2.5">用途</th>
              <th className="text-left px-4 py-2.5">引用</th>
              <th className="text-left px-4 py-2.5">Owner</th>
              <th className="text-left px-4 py-2.5">最近轮换</th>
              <th className="text-left px-4 py-2.5">下次轮换</th>
            </tr></thead>
            <tbody>
              {(keys.data?.data ?? []).map((k) => (
                <tr key={k.id} className="border-t">
                  <td className="px-4 py-2.5 font-mono text-xs">{k.purpose}</td>
                  <td className="px-4 py-2.5 text-gray-500 font-mono text-xs">{k.key_ref}</td>
                  <td className="px-4 py-2.5">{k.owner_role}</td>
                  <td className="px-4 py-2.5 text-gray-500">{k.last_rotated ? fmtTime(k.last_rotated) : "从未"}</td>
                  <td className="px-4 py-2.5 text-gray-500">{k.rotate_before ? fmtTime(k.rotate_before) : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
