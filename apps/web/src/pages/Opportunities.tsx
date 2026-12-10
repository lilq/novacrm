/** P11 商机列表（P12 看板 I2）。 */
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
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
      <div className="bg-background rounded-lg shadow overflow-hidden">
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow>
              <TableHead className="text-left px-4 py-2.5">{t("opportunities.col.name")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("opportunities.col.stage")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("opportunities.col.amount")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("opportunities.col.estimateBid")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("opportunities.col.tenderCode")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("opportunities.col.endType")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {(data?.data ?? []).map((o) => (
              <TableRow key={o.id} className="border-t hover:bg-secondary">
                <TableCell className="px-4 py-2.5">
                  <Link to={`/opportunities/${o.id}`} className="hover:text-primary">
                    {o.window_expired && <span className="text-amber-500 mr-1" title={t("opportunities.windowExpired")}>▲</span>}
                    {o.project_name}
                  </Link>
                </TableCell>
                <TableCell className="px-4 py-2.5">{o.stage_code ?? "-"}</TableCell>
                <TableCell className="px-4 py-2.5">{o.estimate_amount != null ? `¥${Number(o.estimate_amount).toLocaleString()}` : "-"}</TableCell>
                <TableCell className="px-4 py-2.5 text-muted-foreground">{fmtDate(o.estimate_bid_date)}</TableCell>
                <TableCell className="px-4 py-2.5 text-muted-foreground">{o.tender_code ?? "-"}</TableCell>
                <TableCell className="px-4 py-2.5">{o.end_type != null ? t(`opportunities.endType.${END_TYPE_KEYS[o.end_type]}`) : t("opportunities.inProgress")}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {isLoading && <div className="p-4 text-sm text-gray-400">{t("common.loading")}</div>}
        {!isLoading && !data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">{t("common.empty")}</div>}
      </div>
    </div>
  );
}
