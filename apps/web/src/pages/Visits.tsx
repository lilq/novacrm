/** P21 拜访列表/签到（I0-M 提前基础版：GPS 定位 + 关联对象 + 记录；拍照/轨迹完整版 I2）。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { useGeoLocation } from "@/hooks/useGeoLocation";

interface Visit {
  id: number; customer_id: number | null; opp_id: number | null; lead_id: number | null;
  visit_type: number; sign_lat: number | null; sign_lng: number | null;
  sign_time: string | null; location_text: string | null; record_content: string | null;
  creator_name: string | null;
}
interface Opp { id: number; project_name: string; customer_id: number }
interface Customer { id: number; customer_name: string }
interface Lead { id: number; project_name: string }

const VISIT_TYPES = ["初访", "例行拜访", "技术交流", "商务谈判"];

export default function Visits() {

  const qc = useQueryClient();
  const { geo, locate } = useGeoLocation();
  const [showSign, setShowSign] = useState(false);
  const [form, setForm] = useState({ visit_type: 0, customer_id: "", opp_id: "", lead_id: "", record_content: "", location_text: "" });
  const [error, setError] = useState<string | null>(null);

  const visits = useQuery({ queryKey: ["visits"], queryFn: () => api.get<Visit[]>("/visits?page_size=50") });
  const opps = useQuery({ queryKey: ["opps-all"], queryFn: () => api.get<Opp[]>("/opportunities?page_size=200"), enabled: showSign });
  const customers = useQuery({ queryKey: ["customers-all"], queryFn: () => api.get<Customer[]>("/customers?page_size=200"), enabled: showSign });
  const leads = useQuery({ queryKey: ["leads-all"], queryFn: () => api.get<Lead[]>("/leads?page_size=200"), enabled: showSign });

  const sign = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.post("/visits", payload),
    onSuccess: () => { setError(null); setShowSign(false); qc.invalidateQueries({ queryKey: ["visits"] }); },
    onError: (e) => setError(e instanceof Error ? e.message : "签到失败"),
  });

  const submit = () => {
    if (!geo.lat || !geo.lng) {
      setError("未采集定位——拜访真实性验证需要 GPS（先点「采集定位」）");
      return;
    }
    sign.mutate({
      visit_type: form.visit_type + 1,
      customer_id: form.customer_id || null,
      opp_id: form.opp_id || null,
      lead_id: form.lead_id || null,
      record_content: form.record_content || null,
      location_text: form.location_text || `${geo.lat.toFixed(5)}, ${geo.lng.toFixed(5)}`,
      sign_lat: geo.lat,
      sign_lng: geo.lng,
    });
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">拜访（P21 · GPS 签到）</h2>
        <button onClick={() => { setShowSign(true); locate(); }} className="bg-blue-600 text-white rounded px-4 py-1.5 text-sm">📍 拜访签到</button>
      </div>

      <div className="bg-white rounded-lg shadow overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr>
              <th className="text-left px-4 py-2.5">签到时间</th>
              <th className="text-left px-4 py-2.5">类型</th>
              <th className="text-left px-4 py-2.5">定位（经纬度）</th>
              <th className="text-left px-4 py-2.5">拜访记录</th>
              <th className="text-left px-4 py-2.5">签到人</th>
            </tr>
          </thead>
          <tbody>
            {(visits.data?.data ?? []).map((v) => (
              <tr key={v.id} className="border-t hover:bg-gray-50">
                <td className="px-4 py-2.5 text-gray-500 whitespace-nowrap">{fmtTime(v.sign_time)}</td>
                <td className="px-4 py-2.5">{VISIT_TYPES[v.visit_type - 1]}</td>
                <td className="px-4 py-2.5 font-mono text-xs text-blue-600">
                  {v.sign_lat != null ? `${v.sign_lat?.toFixed(5)}, ${v.sign_lng?.toFixed(5)}` : "-"}
                </td>
                <td className="px-4 py-2.5">{v.record_content ?? "-"}</td>
                <td className="px-4 py-2.5 text-gray-500">{v.creator_name}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!visits.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">暂无拜访记录（点右上角「拜访签到」，会采集你的 GPS 定位）</div>}
      </div>

      {showSign && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setShowSign(false)}>
          <div className="bg-white rounded-lg p-6 w-[480px] space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium">拜访签到（时间自动记录 · 定位必填）</h3>
            <div className={`text-xs rounded px-3 py-2 ${geo.lat ? "bg-green-50 text-green-700" : "bg-amber-50 text-amber-700"}`}>
              {geo.loading ? "定位中…" : geo.lat ? `✅ 定位成功：${geo.lat.toFixed(5)}, ${geo.lng?.toFixed(5)}` : `⚠ 未定位：${geo.error ?? "点「采集定位」按钮"}`}
              <button type="button" onClick={locate} className="ml-2 underline">{geo.lat ? "重新定位" : "采集定位"}</button>
            </div>
            {error && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{error}</div>}
            <select className="w-full border rounded px-3 py-2 text-sm" value={form.visit_type} onChange={(e) => setForm({ ...form, visit_type: Number(e.target.value) })}>
              {VISIT_TYPES.map((v, i) => <option key={v} value={i}>{v}</option>)}
            </select>
            <select className="w-full border rounded px-3 py-2 text-sm" value={form.customer_id} onChange={(e) => setForm({ ...form, customer_id: e.target.value, opp_id: "", lead_id: "" })}>
              <option value="">关联客户（三选一必填）</option>
              {(customers.data?.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.customer_name}</option>)}
            </select>
            <select className="w-full border rounded px-3 py-2 text-sm" value={form.opp_id} onChange={(e) => setForm({ ...form, opp_id: e.target.value, customer_id: "", lead_id: "" })}>
              <option value="">关联商机（三选一必填）</option>
              {(opps.data?.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.project_name}</option>)}
            </select>
            <select className="w-full border rounded px-3 py-2 text-sm" value={form.lead_id} onChange={(e) => setForm({ ...form, lead_id: e.target.value, customer_id: "", opp_id: "" })}>
              <option value="">关联线索（三选一必填，出差初访）</option>
              {(leads.data?.data ?? []).map((l) => <option key={l.id} value={l.id}>{l.project_name}</option>)}
            </select>
            <textarea className="w-full border rounded px-3 py-2 text-sm" placeholder="拜访记录（做了什么、聊了什么）" rows={3} value={form.record_content} onChange={(e) => setForm({ ...form, record_content: e.target.value })} />
            <div className="flex justify-end gap-2 pt-2">
              <button onClick={() => setShowSign(false)} className="px-4 py-1.5 text-sm border rounded">取消</button>
              <button onClick={submit} disabled={sign.isPending} className="px-4 py-1.5 text-sm bg-blue-600 text-white rounded disabled:opacity-50">
                {sign.isPending ? "签到中…" : "确认签到"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
