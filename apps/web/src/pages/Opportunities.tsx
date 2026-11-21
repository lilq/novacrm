/** P11 商机列表（P12 看板 I2）。 */
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtDate } from "@/i18n";

interface Opp {
  id: number; project_name: string; customer_id: number; stage_code: string | null;
  estimate_amount: number | null; owner_user_id: number | null; end_type: number | null;
  estimate_bid_date: string | null; window_expired: boolean; tender_code: string | null; last_time: string | null;
}

const END_TYPE_KEYS = ["", "won", "lost", "closed"];

export default function Opportunities() {
  const { t } = useTranslation();
  const { data, isLoading } = useQuery({ queryKey: ["opps"], queryFn: () => api.get<Opp[]>("/opportunities") });
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">{t("opportunities.title")}</h2>
      <div className="bg-white rounded-lg shadow overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr>
              <th className="text-left px-4 py-2.5">{t("opportunities.col.name")}</th>
              <th className="text-left px-4 py-2.5">{t("opportunities.col.stage")}</th>
              <th className="text-left px-4 py-2.5">{t("opportunities.col.amount")}</th>
              <th className="text-left px-4 py-2.5">{t("opportunities.col.estimateBid")}</th>
              <th className="text-left px-4 py-2.5">{t("opportunities.col.tenderCode")}</th>
              <th className="text-left px-4 py-2.5">{t("opportunities.col.endType")}</th>
            </tr>
          </thead>
          <tbody>
            {(data?.data ?? []).map((o) => (
              <tr key={o.id} className="border-t hover:bg-gray-50">
                <td className="px-4 py-2.5">
                  <Link to={`/opportunities/${o.id}`} className="hover:text-blue-600">
                    {o.window_expired && <span className="text-amber-500 mr-1" title={t("opportunities.windowExpired")}>▲</span>}
                    {o.project_name}
                  </Link>
                </td>
                <td className="px-4 py-2.5">{o.stage_code ?? "-"}</td>
                <td className="px-4 py-2.5">{o.estimate_amount != null ? `¥${Number(o.estimate_amount).toLocaleString()}` : "-"}</td>
                <td className="px-4 py-2.5 text-gray-500">{fmtDate(o.estimate_bid_date)}</td>
                <td className="px-4 py-2.5 text-gray-500">{o.tender_code ?? "-"}</td>
                <td className="px-4 py-2.5">{o.end_type != null ? t(`opportunities.endType.${END_TYPE_KEYS[o.end_type]}`) : t("opportunities.inProgress")}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {isLoading && <div className="p-4 text-sm text-gray-400">{t("common.loading")}</div>}
        {!isLoading && !data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">{t("common.empty")}</div>}
      </div>
    </div>
  );
}
