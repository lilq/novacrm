/** P13 商机详情：阶段推进 + 时间线。 */
import { Button, Input } from "@/components/ui";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useParams, Link } from "react-router-dom";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { useTranslation } from "react-i18next";
import { useGeoLocation } from "@/hooks/useGeoLocation";
import { MemoryPanel } from "./MemoryPanel";

interface Opp {
  id: number; project_name: string; customer_id: number; stage_code: string | null;
  win_rate: number | null; estimate_amount: number | null; owner_user_id: number | null;
  end_type: number | null; estimate_bid_date: string | null; tender_code: string | null;
  window_expired: boolean; lead_id: number | null; last_time: string | null;
  timeline: { id: number; category: string | null; content: string | null; time: string }[];
}
interface Stage { id: number; code: string; name: string; rate: number; order_num: number }

export default function OpportunityDetail() {
  const { t } = useTranslation();
  const [follow, setFollow] = useState("");
  const { geo, locate } = useGeoLocation();
  const { id } = useParams();
  const qc = useQueryClient();
  const opp = useQuery({ queryKey: ["opp", id], queryFn: () => api.get<Opp>(`/opportunities/${id}`) });
  const stages = useQuery({ queryKey: ["stages"], queryFn: () => api.get<Stage[]>("/fields-flow/stages") });

  const advance = useMutation({
    mutationFn: (stage_code: string) => api.post(`/opportunities/${id}/stage`, { stage_code }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["opp", id] }),
  });
  const addFollow = useMutation({
    mutationFn: () => api.post("/activities", { lng: geo.lat && geo.lng ? geo.lng : null, lat: geo.lat && geo.lng ? geo.lat : null, location_text: geo.lat && geo.lng ? `${geo.lat.toFixed(5)}, ${geo.lng.toFixed(5)}` : null, activity_type: 3, activity_type_id: id, content: follow }),
    onSuccess: () => { setFollow(""); qc.invalidateQueries({ queryKey: ["opp", id] }); },
  });
  const setEnd = useMutation({
    mutationFn: (end_type: number) => api.post(`/opportunities/${id}/end`, { end_type }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["opp", id] }),
  });
  const del = useMutation({
    mutationFn: () => api.post(`/opportunities/${id}/delete`, {}),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["opps"] }); window.location.href = "/opportunities"; },
  });

  if (opp.isLoading) return <div className="text-sm text-gray-400">{t("common.loading")}</div>;
  const o = opp.data?.data;
  if (!o) return <div className="text-sm text-gray-400">商机不存在</div>;

  return (
    <div className="space-y-4 max-w-4xl">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">
          {o.window_expired && <span className="text-amber-500 mr-1" title={t("opportunities.windowExpired")}>▲</span>}
          {o.project_name}
        </h2>
        <Link to="/opportunities" className="text-sm text-muted-foreground hover:text-primary">← 返回列表</Link>
      </div>
      <div className="bg-background rounded-lg shadow p-5 grid grid-cols-3 gap-y-3 text-sm">
        <Field label={t("opportunities.detail.customer")} value={<Link className="text-primary" to={`/customers/${o.customer_id}`}>{t("opportunities.detail.viewCustomer")}</Link>} />
        <Field label={t("opportunities.detail.sourceLead")} value={o.lead_id ? <Link className="text-primary" to={`/leads/${o.lead_id}`}>{t("opportunities.detail.viewLead")}</Link> : "-"} />
        <Field label={t("customers.col.owner")} value={o.owner_user_id ?? "-"} />
        <Field label={t("opportunities.detail.stage")} value={o.stage_code ?? "-"} />
        <Field label={t("opportunities.detail.winRate")} value={o.win_rate != null ? `${o.win_rate}%` : "-"} />
        <Field label={t("opportunities.detail.amount")} value={o.estimate_amount != null ? `¥${Number(o.estimate_amount).toLocaleString()}` : "-"} />
        <Field label={t("opportunities.col.estimateBid")} value={o.estimate_bid_date?.slice(0, 10) ?? "-"} />
        <Field label={t("opportunities.col.tenderCode")} value={o.tender_code ?? "-"} />
        <Field label={t("opportunities.col.endType")} value={o.end_type != null ? ["", t("opportunities.endType.won"), t("opportunities.endType.lost"), t("opportunities.endType.closed")][o.end_type] : t("opportunities.inProgress")} />
      </div>

      <div className="bg-background rounded-lg shadow p-5">
        <div className="text-sm font-medium mb-3">{t("opportunities.detail.advanceTitle")}</div>
        <div className="flex flex-wrap gap-2">
          {(stages.data?.data ?? []).map((s) => (
            <Button key={s.code} disabled={o.stage_code === s.code} onClick={() => advance.mutate(s.code)}
              className={`px-3 py-1.5 text-sm rounded border ${o.stage_code === s.code ? "bg-primary text-white border-primary" : "hover:bg-secondary"}`}>
              {s.name}（{s.rate}%）
            </Button>
          ))}
        </div>
      </div>

      <div className="bg-background rounded-lg shadow p-5 space-y-3">
        <div className="text-sm font-medium">跟进记录</div>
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
          {(o.timeline ?? []).map((tm) => (
            <div key={tm.id} className="py-2 border-b last:border-0 text-sm">
              <div className="text-foreground">{tm.content}</div>
              <div className="text-xs text-gray-400">{fmtTime(tm.time)} · {tm.category}</div>
            </div>
          ))}
          {!o.timeline.length && <div className="text-sm text-gray-400 py-2">{t("customers.detail.noRecords")}</div>}
        </div>
      </div>

      {o.end_type == null && (
        <div className="bg-background rounded-lg shadow p-5 space-y-3">
          <div className="text-sm font-medium">商机终态（中标/失标/合同签订——业务闭环终点；中标/失标须先归档分析报告，I5 起走 Plan 人确认）</div>
          <div className="flex gap-2 text-sm">
            <Button onClick={() => setEnd.mutate(1)} disabled={setEnd.isPending} className="bg-green-600 text-white rounded px-4 py-1.5">🏆 中标</Button>
            <Button onClick={() => setEnd.mutate(2)} disabled={setEnd.isPending} className="bg-red-600 text-white rounded px-4 py-1.5">失标</Button>
            <Button onClick={() => setEnd.mutate(3)} disabled={setEnd.isPending} className="border rounded px-4 py-1.5">📝 合同签订</Button>
          </div>
        </div>
      )}

      {/* I7：「AI 记住的」——锚定到该项目的承诺事项（历史参考，不参与授权判断） */}
      {id && <MemoryPanel anchorType="project" anchorId={id} />}

      <div className="bg-background rounded-lg shadow p-5">
        <Button onClick={() => { if (confirm("确定删除该商机？30 天内可在回收站恢复")) del.mutate(); }}
          className="text-sm text-destructive border border-red-200 rounded px-3 py-1.5 hover:bg-red-50">删除商机（进回收站）</Button>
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
