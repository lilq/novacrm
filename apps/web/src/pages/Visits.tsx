/** P21 拜访（业务流：①创建拜访计划 → ②到场打卡 → 签到与跟进合一存储）。 */
import { Button, Input, NativeSelect, Textarea } from "@/components/ui";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { useGeoLocation } from "@/hooks/useGeoLocation";

interface Visit {
  id: number; customer_id: number | null; opp_id: number | null; lead_id: number | null;
  visit_type: number; status: number; plan_time: string | null; purpose: string | null;
  sign_lat: number | null; sign_lng: number | null; sign_time: string | null;
  location_text: string | null; record_content: string | null; creator_name: string | null;
}
interface Opp { id: number; project_name: string }
interface Customer { id: number; customer_name: string }
interface Lead { id: number; project_name: string }

const VISIT_TYPES = ["初访", "例行拜访", "技术交流", "商务谈判"];
const STATUS_LABEL = ["计划中", "已完成", "已取消"];

export default function Visits() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { geo, locate } = useGeoLocation();
  const [tab, setTab] = useState<0 | 1>(0);
  const [showPlan, setShowPlan] = useState(false);
  const [signing, setSigning] = useState<Visit | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [planForm, setPlanForm] = useState({ visit_type: 0, customer_id: "", opp_id: "", lead_id: "", plan_time: "", purpose: "" });
  const [signForm, setSignForm] = useState({ record_content: "", location_text: "" });

  const visits = useQuery({ queryKey: ["visits", tab], queryFn: () => api.get<Visit[]>(`/visits?status=${tab}&page_size=50`) });
  const opps = useQuery({ queryKey: ["opps-all"], queryFn: () => api.get<Opp[]>("/opportunities?page_size=200"), enabled: showPlan });
  const customers = useQuery({ queryKey: ["customers-all"], queryFn: () => api.get<Customer[]>("/customers?page_size=200"), enabled: showPlan });
  const leads = useQuery({ queryKey: ["leads-all"], queryFn: () => api.get<Lead[]>("/leads?page_size=200"), enabled: showPlan });

  const createPlan = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.post("/visits", payload),
    onSuccess: () => { setError(null); setShowPlan(false); qc.invalidateQueries({ queryKey: ["visits"] }); },
    onError: (e) => setError(e instanceof Error ? e.message : "创建失败"),
  });
  const signin = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.post(`/visits/${signing!.id}/signin`, payload),
    onSuccess: () => { setError(null); setSigning(null); qc.invalidateQueries({ queryKey: ["visits"] }); },
    onError: (e) => setError(e instanceof Error ? e.message : "打卡失败"),
  });

  const submitPlan = () => {
    if (!planForm.plan_time) { setError("计划拜访时间必填"); return; }
    if (!planForm.customer_id && !planForm.opp_id && !planForm.lead_id) { setError("必须关联客户/商机/线索至少其一"); return; }
    createPlan.mutate({
      visit_type: planForm.visit_type + 1,
      customer_id: planForm.customer_id || null,
      opp_id: planForm.opp_id || null,
      lead_id: planForm.lead_id || null,
      plan_time: new Date(planForm.plan_time).toISOString(),
      purpose: planForm.purpose || null,
    });
  };

  const submitSign = () => {
    if (!geo.lat || !geo.lng) { setError("未采集定位——拜访真实性验证需要 GPS（先点「采集定位」）"); return; }
    if (!signForm.record_content) { setError("请填写拜访记录（做了什么）"); return; }
    signin.mutate({
      sign_lat: geo.lat, sign_lng: geo.lng,
      location_text: signForm.location_text || `${geo.lat.toFixed(5)}, ${geo.lng.toFixed(5)}`,
      record_content: signForm.record_content,
    });
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">拜访（计划 → 打卡 → 记录合一）</h2>
        {tab === 0 && (
          <Button onClick={() => { setShowPlan(true); setError(null); }} className="bg-primary text-white rounded px-4 py-1.5 text-sm">+ 新建拜访计划</Button>
        )}
      </div>

      <div className="flex gap-2">
        <Button onClick={() => setTab(0)} className={`px-3 py-1.5 text-sm rounded ${tab === 0 ? "bg-primary text-white" : "bg-background border"}`}>我的计划</Button>
        <Button onClick={() => setTab(1)} className={`px-3 py-1.5 text-sm rounded ${tab === 1 ? "bg-primary text-white" : "bg-background border"}`}>已完成拜访</Button>
      </div>

      {error && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{error}</div>}

      <div className="space-y-3">
        {(visits.data?.data ?? []).map((v) => (
          <div key={v.id} className="bg-background rounded-lg shadow p-4">
            <div className="flex justify-between items-start">
              <div>
                <div className="text-sm font-medium">
                  {VISIT_TYPES[v.visit_type - 1]} · {STATUS_LABEL[v.status]}
                  <span className="text-xs text-gray-400 ml-2">
                    {v.status === 0 ? `计划时间：${fmtTime(v.plan_time)}` : `签到：${fmtTime(v.sign_time)}`}
                  </span>
                </div>
                <div className="text-sm text-foreground mt-1">{v.purpose ?? "-"}</div>
                {v.status === 1 && (
                  <div className="text-xs text-green-600 mt-1">
                    📍 {v.location_text ?? `${v.sign_lat?.toFixed(5)}, ${v.sign_lng?.toFixed(5)}`}
                    <span className="ml-2">{fmtTime(v.sign_time)}</span>
                  </div>
                )}
                {v.status === 1 && v.record_content && <div className="text-sm text-muted-foreground mt-1">{v.record_content}</div>}
                <div className="text-xs text-gray-400 mt-1">签到人：{v.creator_name}</div>
              </div>
              {v.status === 0 && (
                <Button onClick={() => { setSigning(v); setError(null); locate(); }} className="bg-green-600 text-white rounded px-4 py-1.5 text-sm shrink-0">📍 去打卡</Button>
              )}
            </div>
          </div>
        ))}
        {!visits.data?.data?.length && (
          <div className="bg-background rounded-lg shadow p-8 text-sm text-gray-400 text-center">
            {tab === 0 ? "暂无拜访计划——点右上角「+ 新建拜访计划」（先计划，后打卡）" : "暂无已完成拜访"}
          </div>
        )}
      </div>

      {showPlan && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setShowPlan(false)}>
          <div className="bg-background rounded-lg p-6 w-[480px] space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium">新建拜访计划（① 先计划）</h3>
            <NativeSelect className="w-full border rounded px-3 py-2 text-sm" value={planForm.visit_type} onChange={(e) => setPlanForm({ ...planForm, visit_type: Number(e.target.value) })}>
              {VISIT_TYPES.map((v, i) => <option key={v} value={i}>{v}</option>)}
            </NativeSelect>
            <NativeSelect className="w-full border rounded px-3 py-2 text-sm" value={planForm.customer_id} onChange={(e) => setPlanForm({ ...planForm, customer_id: e.target.value })}>
              <option value="">关联客户（三选一必填）</option>
              {(customers.data?.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.customer_name}</option>)}
            </NativeSelect>
            <NativeSelect className="w-full border rounded px-3 py-2 text-sm" value={planForm.opp_id} onChange={(e) => setPlanForm({ ...planForm, opp_id: e.target.value })}>
              <option value="">关联商机（可与客户同时关联）</option>
              {(opps.data?.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.project_name}</option>)}
            </NativeSelect>
            <NativeSelect className="w-full border rounded px-3 py-2 text-sm" value={planForm.lead_id} onChange={(e) => setPlanForm({ ...planForm, lead_id: e.target.value })}>
              <option value="">关联线索（出差初访）</option>
              {(leads.data?.data ?? []).map((l) => <option key={l.id} value={l.id}>{l.project_name}</option>)}
            </NativeSelect>
            <Input className="w-full border rounded px-3 py-2 text-sm" type="datetime-local" value={planForm.plan_time} onChange={(e) => setPlanForm({ ...planForm, plan_time: e.target.value })} />
            <Input className="w-full border rounded px-3 py-2 text-sm" placeholder="拜访目的（要做什么）" value={planForm.purpose} onChange={(e) => setPlanForm({ ...planForm, purpose: e.target.value })} />
            <div className="flex justify-end gap-2 pt-2">
              <Button onClick={() => setShowPlan(false)} className="px-4 py-1.5 text-sm border rounded">{t("common.cancel")}</Button>
              <Button onClick={submitPlan} disabled={createPlan.isPending} className="px-4 py-1.5 text-sm bg-primary text-white rounded disabled:opacity-50">
                {createPlan.isPending ? "创建中…" : "创建计划"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {signing && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setSigning(null)}>
          <div className="bg-background rounded-lg p-6 w-[480px] space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium">📍 到场打卡（② 签到 + 跟进记录合一）</h3>
            <div className="text-sm bg-secondary rounded px-3 py-2">
              计划：{VISIT_TYPES[signing.visit_type - 1]} · {fmtTime(signing.plan_time)}<br />
              目的：{signing.purpose ?? "-"}
            </div>
            <div className={`text-xs rounded px-3 py-2 ${geo.lat ? "bg-green-50 text-green-700" : "bg-amber-50 text-amber-700"}`}>
              {geo.loading ? "定位中…" : geo.lat ? `✅ 定位成功：${geo.lat.toFixed(5)}, ${geo.lng?.toFixed(5)}（自动记录，不可改）` : `⚠ 未定位：${geo.error ?? "点「采集定位」"}`}
              <Button type="button" onClick={locate} className="ml-2 underline">{geo.lat ? "重新定位" : "采集定位"}</Button>
            </div>
            <Textarea className="w-full border rounded px-3 py-2 text-sm" rows={3} placeholder="拜访记录：做了什么、聊了什么（与打卡的 GPS/时间一起存储）"
              value={signForm.record_content} onChange={(e) => setSignForm({ ...signForm, record_content: e.target.value })} />
            <Input className="w-full border rounded px-3 py-2 text-sm" placeholder="地点描述（可选，默认记录 GPS 坐标）" value={signForm.location_text} onChange={(e) => setSignForm({ ...signForm, location_text: e.target.value })} />
            <div className="flex justify-end gap-2 pt-2">
              <Button onClick={() => setSigning(null)} className="px-4 py-1.5 text-sm border rounded">{t("common.cancel")}</Button>
              <Button onClick={submitSign} disabled={signin.isPending} className="px-4 py-1.5 text-sm bg-green-600 text-white rounded disabled:opacity-50">
                {signin.isPending ? "打卡中…" : "📍 确认打卡（签到=跟进）"}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
