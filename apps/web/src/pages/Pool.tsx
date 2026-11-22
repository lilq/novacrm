/** P05 线索公海 / P09 客户公海（I2 基础版）：在池列表 + 领取 + 退回（负责人）+ 冷却提示。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";
import { useTranslation } from "react-i18next";

interface PoolRow {
  id: number;
  project_name?: string;
  customer_name?: string;
  contact_name?: string | null;
  contact_mobile_mask?: string | null;
  customer_code?: string;
  intent_amount?: number | null;
  pool_time: string | null;
  pre_owner_user_id: number | null;
  can_claim: boolean;
  cooldown_reason: string | null;
}

function poolErrMsg(e: unknown): string {
  if (e instanceof ApiError) {
    const errors = (e.detail as { detail?: { errors?: string[] } } | undefined)?.detail?.errors;
    const msg = (e.detail as { detail?: { message?: string } } | undefined)?.detail?.message;
    return errors?.[0] ?? msg ?? `操作失败（${e.message}）`;
  }
  return "操作失败";
}

export default function Pool() {
  const { t } = useTranslation();
  const [objType, setObjType] = useState<1 | 2>(1); // 1线索公海 / 2客户公海
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);

  const { data, isLoading, error } = useQuery({
    queryKey: ["pool", objType],
    queryFn: () => api.get<PoolRow[]>(`/pool/${objType === 1 ? "leads" : "customers"}`),
    retry: false,
  });

  const act = useMutation({
    mutationFn: ({ id, action }: { id: number; action: "claim" | "return" }) =>
      api.post(`/pool/${objType === 1 ? "leads" : "customers"}/${id}/${action}`),
    onSuccess: () => {
      setMsg(null);
      qc.invalidateQueries({ queryKey: ["pool"] });
      qc.invalidateQueries({ queryKey: ["leads"] });
      qc.invalidateQueries({ queryKey: ["customers"] });
    },
    onError: (e) => setMsg(poolErrMsg(e)),
  });

  const disabled = error instanceof ApiError && error.code === "POOL.DISABLED";

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h2 className="text-lg font-semibold">{objType === 1 ? t("pool.leadsTitle") : t("pool.customersTitle")}</h2>
        <div className="flex rounded border overflow-hidden text-sm">
          <button
            className={`px-3 py-1.5 ${objType === 1 ? "bg-blue-600 text-white" : "bg-white hover:bg-gray-50"}`}
            onClick={() => setObjType(1)}
          >
            {t("pool.tabLeads")}
          </button>
          <button
            className={`px-3 py-1.5 ${objType === 2 ? "bg-blue-600 text-white" : "bg-white hover:bg-gray-50"}`}
            onClick={() => setObjType(2)}
          >
            {t("pool.tabCustomers")}
          </button>
        </div>
      </div>

      {disabled && (
        <div className="text-sm text-amber-700 bg-amber-50 rounded px-3 py-2">
          {t("pool.disabledHint")}
        </div>
      )}
      {msg && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{msg}</div>}

      {!disabled && (
        <div className="bg-white rounded-lg shadow overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500">
              <tr>
                <th className="text-left px-4 py-2.5">{objType === 1 ? t("pool.col.project") : t("pool.col.customer")}</th>
                {objType === 1 && <th className="text-left px-4 py-2.5">{t("pool.col.contact")}</th>}
                {objType === 1 && <th className="text-left px-4 py-2.5">{t("pool.col.amount")}</th>}
                <th className="text-left px-4 py-2.5">{t("pool.col.poolTime")}</th>
                <th className="text-left px-4 py-2.5">{t("pool.col.preOwner")}</th>
                <th className="text-right px-4 py-2.5">{t("pool.col.action")}</th>
              </tr>
            </thead>
            <tbody>
              {(data?.data ?? []).map((r) => (
                <tr key={r.id} className="border-t hover:bg-gray-50">
                  <td className="px-4 py-2.5 font-medium">{r.project_name ?? r.customer_name}</td>
                  {objType === 1 && (
                    <td className="px-4 py-2.5 text-gray-500">
                      {r.contact_name ?? "-"}{r.contact_mobile_mask ? ` · ${r.contact_mobile_mask}` : ""}
                    </td>
                  )}
                  {objType === 1 && <td className="px-4 py-2.5 text-gray-500">{r.intent_amount ?? "-"}</td>}
                  <td className="px-4 py-2.5 text-gray-500">{fmtTime(r.pool_time) ?? "-"}</td>
                  <td className="px-4 py-2.5 text-gray-500">{r.pre_owner_user_id ?? "-"}</td>
                  <td className="px-4 py-2.5 text-right">
                    {r.can_claim ? (
                      <button
                        className="px-3 py-1 text-xs bg-blue-600 text-white rounded"
                        disabled={act.isPending}
                        onClick={() => act.mutate({ id: r.id, action: "claim" })}
                      >
                        {t("pool.claim")}
                      </button>
                    ) : (
                      <span className="text-xs text-gray-400" title={r.cooldown_reason ?? ""}>{t("pool.cooldown")}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {isLoading && <div className="p-4 text-sm text-gray-400">{t("common.loading")}</div>}
          {!isLoading && !data?.data?.length && (
            <div className="p-8 text-sm text-gray-400 text-center">{t("pool.emptyHint")}</div>
          )}
        </div>
      )}
      <div className="text-xs text-gray-400">
        {t("pool.ruleHint")}
      </div>
    </div>
  );
}
