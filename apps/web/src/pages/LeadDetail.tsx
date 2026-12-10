/** P04 线索详情：卡片 + 立项 + 跟进。 */
import { Button, Input } from "@/components/ui";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useParams, Link } from "react-router-dom";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { useTranslation } from "react-i18next";
import { useGeoLocation } from "@/hooks/useGeoLocation";

interface Lead {
  id: number; lead_unique_code: string; project_name: string; source_type: number; status: number;
  intent_amount: number | null; contact_name: string | null; contact_mobile_mask: string | null;
  tender_code: string | null; estimate_bid_date: string | null; stale: boolean;
  project_id: number | null; customer_id: number | null; last_time: string | null; last_content: string | null;
}
interface Activity { id: number; category: string | null; content: string | null; time: string }

export default function LeadDetail() {
  const { t } = useTranslation();
  const { id } = useParams();
  const qc = useQueryClient();
  const [follow, setFollow] = useState("");
  const { geo, locate } = useGeoLocation();
  const [estName, setEstName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const lead = useQuery({ queryKey: ["lead", id], queryFn: () => api.get<Lead>(`/leads/${id}`) });
  const acts = useQuery({ queryKey: ["lead-acts", id], queryFn: () => api.get<Activity[]>(`/activities?activity_type=1&activity_type_id=${id}`) });

  const establish = useMutation({
    mutationFn: () => api.post<{ customer: { id: number }; opportunity: { id: number } }>(`/leads/${id}/establish`, { customer_name: estName || undefined }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["lead", id] }),
    onError: (e) => setError(e.message),
  });
  const addFollow = useMutation({
    mutationFn: () => api.post("/activities", { lng: geo.lat && geo.lng ? geo.lng : null, lat: geo.lat && geo.lng ? geo.lat : null, location_text: geo.lat && geo.lng ? `${geo.lat.toFixed(5)}, ${geo.lng.toFixed(5)}` : null, activity_type: 1, activity_type_id: id, content: follow }),  // 字符串透传（bigint 安全）
    onSuccess: () => { setFollow(""); qc.invalidateQueries({ queryKey: ["lead-acts", id] }); qc.invalidateQueries({ queryKey: ["lead", id] }); },
  });
  const del = useMutation({
    mutationFn: () => api.post(`/leads/${id}/delete`, {}),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["leads"] }); window.location.href = "/leads"; },
  });
  const setStatus = useMutation({
    mutationFn: (status: number) => api.post(`/leads/${id}/status`, { status }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["lead", id] }),
  });

  if (lead.isLoading) return <div className="text-sm text-gray-400">{t("common.loading")}</div>;
  const l = lead.data?.data;
  if (!l) return <div className="text-sm text-gray-400">线索不存在</div>;

  return (
    <div className="space-y-4 max-w-4xl">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">
          {l.stale && <span className="text-destructive mr-1" title={t("leads.staleMark")}>●</span>}
          {l.project_name}
          <span className="text-sm text-gray-400 ml-3">{l.lead_unique_code}</span>
        </h2>
        <Link to="/leads" className="text-sm text-muted-foreground hover:text-primary">← 返回列表</Link>
      </div>

      <div className="bg-background rounded-lg shadow p-5 grid grid-cols-3 gap-y-3 text-sm">
        <Field label={t("leads.col.status")} value={[t("leads.status.pending"), t("leads.status.following"), t("leads.status.nurture"), t("leads.status.established"), t("leads.status.invalid")][l.status]} />
        <Field label={t("leads.detail.source")} value={[t("leads.source.notice"), t("leads.source.bidPlatform"), t("leads.source.website"), t("leads.source.ads"), t("leads.source.referral"), t("leads.source.import"), t("leads.source.manual")][l.source_type - 1] ?? l.source_type} />
        <Field label={t("leads.detail.intentAmount")} value={l.intent_amount != null ? `¥${Number(l.intent_amount).toLocaleString()}` : "-"} />
        <Field label={t("customers.detail.contacts")} value={`${l.contact_name ?? "-"} ${l.contact_mobile_mask ?? ""}`} />
        <Field label={t("opportunities.col.tenderCode")} value={l.tender_code ?? "-"} />
        <Field label={t("opportunities.col.estimateBid")} value={l.estimate_bid_date?.slice(0, 10) ?? "-"} />
        {l.status === 3 && (
          <>
            <Field label={t("leads.detail.establishedCustomer")} value={<Link className="text-primary" to={`/customers/${l.customer_id}`}>{t("opportunities.detail.viewCustomer")}</Link>} />
            <Field label={t("leads.detail.establishedOpp")} value={<Link className="text-primary" to={`/opportunities/${l.project_id}`}>{t("leads.detail.viewOpp")}</Link>} />
          </>
        )}
      </div>

      {l.status !== 3 && l.status !== 4 && (
        <div className="bg-background rounded-lg shadow p-5 space-y-3">
          <div className="text-sm font-medium">立项（线索转商机：一个事务生成 客户 + 联系人 + 商机，并回填链路）</div>
          {error && <div className="text-sm text-destructive">{error}</div>}
          <div className="flex gap-2">
            <Input className="flex-1 border rounded px-3 py-2 text-sm" placeholder={t("leads.detail.customerName")} value={estName} onChange={(e) => setEstName(e.target.value)} />
            <Button disabled={establish.isPending} onClick={() => establish.mutate()} className="bg-primary text-white rounded px-4 py-2 text-sm disabled:opacity-50">
              {establish.isPending ? t("leads.detail.establishing") : t("leads.detail.establish")}
            </Button>
          </div>
          <div className="flex gap-2 text-sm">
            <Button onClick={() => setStatus.mutate(2)} className="border rounded px-3 py-1.5">{t("leads.detail.toNurture")}</Button>
            <Button onClick={() => setStatus.mutate(4)} className="border rounded px-3 py-1.5 text-destructive">{t("leads.detail.markInvalid")}</Button>
          </div>
          <div className="pt-2">
            <Button onClick={() => { if (confirm("确定删除该线索？30 天内可在回收站恢复")) del.mutate(); }}
              className="text-sm text-destructive border border-red-200 rounded px-3 py-1.5 hover:bg-red-50">删除线索（进回收站）</Button>
          </div>
        </div>
      )}

      <div className="bg-background rounded-lg shadow p-5 space-y-3">
        <div className="text-sm font-medium">{t("leads.detail.followTitle")}</div>
        <div className="flex gap-2">
          <Input className="flex-1 border rounded px-3 py-2 text-sm" placeholder={t("leads.detail.followPlaceholder")} value={follow} onChange={(e) => setFollow(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && follow && addFollow.mutate()} />
          <Button disabled={!follow || addFollow.isPending} onClick={() => addFollow.mutate()} className="bg-primary text-white rounded px-4 py-2 text-sm disabled:opacity-50">{t("leads.detail.submit")}</Button>
        <div className="flex items-center gap-2 text-xs">
          <Button type="button" onClick={locate} className="border rounded px-2 py-1 hover:bg-secondary">
            {geo.loading ? "定位中…" : geo.lat ? `📍 ${geo.lat.toFixed(5)}, ${geo.lng?.toFixed(5)}` : "📍 采集定位"}
          </Button>
          {geo.error && <span className="text-amber-600">{geo.error}（可手动继续，但拜访真实性需定位）</span>}
        </div>
        </div>
        <div>
          {(acts.data?.data ?? []).map((a) => (
            <div key={a.id} className="py-2 border-b last:border-0 text-sm">
              <div className="text-foreground">{a.content}</div>
              <div className="text-xs text-gray-400">{fmtTime(a.time)}</div>
            </div>
          ))}
          {!acts.data?.data?.length && <div className="text-sm text-gray-400 py-2">{t("leads.detail.noFollow")}</div>}
        </div>
      </div>
    </div>
  );
}

function Field({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <div className="text-xs text-gray-400">{label}</div>
      <div>{value}</div>
    </div>
  );
}
