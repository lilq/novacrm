/** P13 商机详情：阶段推进 + 时间线。 */
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useParams, Link } from "react-router-dom";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { useTranslation } from "react-i18next";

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
  const { id } = useParams();
  const qc = useQueryClient();
  const opp = useQuery({ queryKey: ["opp", id], queryFn: () => api.get<Opp>(`/opportunities/${id}`) });
  const stages = useQuery({ queryKey: ["stages"], queryFn: () => api.get<Stage[]>("/fields-flow/stages") });

  const advance = useMutation({
    mutationFn: (stage_code: string) => api.post(`/opportunities/${id}/stage`, { stage_code }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["opp", id] }),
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
        <Link to="/opportunities" className="text-sm text-gray-500 hover:text-blue-600">← 返回列表</Link>
      </div>
      <div className="bg-white rounded-lg shadow p-5 grid grid-cols-3 gap-y-3 text-sm">
        <Field label={t("opportunities.detail.customer")} value={<Link className="text-blue-600" to={`/customers/${o.customer_id}`}>{t("opportunities.detail.viewCustomer")}</Link>} />
        <Field label={t("opportunities.detail.sourceLead")} value={o.lead_id ? <Link className="text-blue-600" to={`/leads/${o.lead_id}`}>{t("opportunities.detail.viewLead")}</Link> : "-"} />
        <Field label={t("customers.col.owner")} value={o.owner_user_id ?? "-"} />
        <Field label={t("opportunities.detail.stage")} value={o.stage_code ?? "-"} />
        <Field label={t("opportunities.detail.winRate")} value={o.win_rate != null ? `${o.win_rate}%` : "-"} />
        <Field label={t("opportunities.detail.amount")} value={o.estimate_amount != null ? `¥${Number(o.estimate_amount).toLocaleString()}` : "-"} />
        <Field label={t("opportunities.col.estimateBid")} value={o.estimate_bid_date?.slice(0, 10) ?? "-"} />
        <Field label={t("opportunities.col.tenderCode")} value={o.tender_code ?? "-"} />
        <Field label={t("opportunities.col.endType")} value={o.end_type != null ? ["", t("opportunities.endType.won"), t("opportunities.endType.lost"), t("opportunities.endType.closed")][o.end_type] : t("opportunities.inProgress")} />
      </div>

      <div className="bg-white rounded-lg shadow p-5">
        <div className="text-sm font-medium mb-3">{t("opportunities.detail.advanceTitle")}</div>
        <div className="flex flex-wrap gap-2">
          {(stages.data?.data ?? []).map((s) => (
            <button key={s.code} disabled={o.stage_code === s.code} onClick={() => advance.mutate(s.code)}
              className={`px-3 py-1.5 text-sm rounded border ${o.stage_code === s.code ? "bg-blue-600 text-white border-blue-600" : "hover:bg-gray-50"}`}>
              {s.name}（{s.rate}%）
            </button>
          ))}
        </div>
      </div>

      <div className="bg-white rounded-lg shadow p-5">
        <div className="text-sm font-medium mb-2">{t("opportunities.detail.timeline")}</div>
        {o.timeline.map((t) => (
          <div key={t.id} className="py-2 border-b last:border-0 text-sm">
            <div className="text-gray-700">{t.content}</div>
            <div className="text-xs text-gray-400">{fmtTime(t.time)} · {t.category}</div>
          </div>
        ))}
        {!o.timeline.length && <div className="text-sm text-gray-400 py-2">{t("customers.detail.noRecords")}</div>}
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