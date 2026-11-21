/** P07 客户列表。 */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtDate } from "@/i18n";

interface Customer { id: number; customer_code: string; customer_name: string; owner_user_id: number | null; mobile_mask: string | null; last_time: string | null }

export default function Customers() {
  const { t } = useTranslation();
  const [keyword, setKeyword] = useState("");
  const { data, isLoading } = useQuery({
    queryKey: ["customers", keyword],
    queryFn: () => api.get<Customer[]>(`/customers?keyword=${encodeURIComponent(keyword)}`),
  });
  return (
    <div className="space-y-4">
      <div className="flex justify-between">
        <h2 className="text-lg font-semibold">{t("customers.title")}</h2>
        <input className="border rounded px-3 py-1.5 text-sm w-56" placeholder={t("customers.searchPlaceholder")} value={keyword} onChange={(e) => setKeyword(e.target.value)} />
      </div>
      <div className="bg-white rounded-lg shadow overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr>
              <th className="text-left px-4 py-2.5">{t("customers.col.code")}</th>
              <th className="text-left px-4 py-2.5">{t("customers.col.name")}</th>
              <th className="text-left px-4 py-2.5">{t("customers.col.owner")}</th>
              <th className="text-left px-4 py-2.5">{t("customers.col.mobile")}</th>
              <th className="text-left px-4 py-2.5">{t("customers.col.lastFollow")}</th>
            </tr>
          </thead>
          <tbody>
            {(data?.data ?? []).map((c) => (
              <tr key={c.id} className="border-t hover:bg-gray-50">
                <td className="px-4 py-2.5 text-gray-500">{c.customer_code}</td>
                <td className="px-4 py-2.5"><Link to={`/customers/${c.id}`} className="hover:text-blue-600">{c.customer_name}</Link></td>
                <td className="px-4 py-2.5 text-gray-500">{c.owner_user_id ?? "-"}</td>
                <td className="px-4 py-2.5">{c.mobile_mask ?? "-"}</td>
                <td className="px-4 py-2.5 text-gray-500">{fmtDate(c.last_time)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {isLoading && <div className="p-4 text-sm text-gray-400">{t("common.loading")}</div>}
        {!isLoading && !data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">{t("customers.emptyHint")}</div>}
      </div>
    </div>
  );
}
