/** P05 线索公海 / P09 客户公海（I2 基础版）：在池列表 + 领取 + 退回（负责人）+ 冷却提示。 */
import { Button, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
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
          <Button
            className={`px-3 py-1.5 ${objType === 1 ? "bg-primary text-white" : "bg-background hover:bg-secondary"}`}
            onClick={() => setObjType(1)}
          >
            {t("pool.tabLeads")}
          </Button>
          <Button
            className={`px-3 py-1.5 ${objType === 2 ? "bg-primary text-white" : "bg-background hover:bg-secondary"}`}
            onClick={() => setObjType(2)}
          >
            {t("pool.tabCustomers")}
          </Button>
        </div>
      </div>

      {disabled && (
        <div className="text-sm text-amber-700 bg-amber-50 rounded px-3 py-2">
          {t("pool.disabledHint")}
        </div>
      )}
      {msg && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{msg}</div>}

      {!disabled && (
        <div className="bg-background rounded-lg shadow overflow-hidden">
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow>
                <TableHead className="text-left px-4 py-2.5">{objType === 1 ? t("pool.col.project") : t("pool.col.customer")}</TableHead>
                {objType === 1 && <TableHead className="text-left px-4 py-2.5">{t("pool.col.contact")}</TableHead>}
                {objType === 1 && <TableHead className="text-left px-4 py-2.5">{t("pool.col.amount")}</TableHead>}
                <TableHead className="text-left px-4 py-2.5">{t("pool.col.poolTime")}</TableHead>
                <TableHead className="text-left px-4 py-2.5">{t("pool.col.preOwner")}</TableHead>
                <TableHead className="text-right px-4 py-2.5">{t("pool.col.action")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {(data?.data ?? []).map((r) => (
                <TableRow key={r.id} className="border-t hover:bg-secondary">
                  <TableCell className="px-4 py-2.5 font-medium">{r.project_name ?? r.customer_name}</TableCell>
                  {objType === 1 && (
                    <TableCell className="px-4 py-2.5 text-muted-foreground">
                      {r.contact_name ?? "-"}{r.contact_mobile_mask ? ` · ${r.contact_mobile_mask}` : ""}
                    </TableCell>
                  )}
                  {objType === 1 && <TableCell className="px-4 py-2.5 text-muted-foreground">{r.intent_amount ?? "-"}</TableCell>}
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{fmtTime(r.pool_time) ?? "-"}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{r.pre_owner_user_id ?? "-"}</TableCell>
                  <TableCell className="px-4 py-2.5 text-right">
                    {r.can_claim ? (
                      <Button
                        className="px-3 py-1 text-xs bg-primary text-white rounded"
                        disabled={act.isPending}
                        onClick={() => act.mutate({ id: r.id, action: "claim" })}
                      >
                        {t("pool.claim")}
                      </Button>
                    ) : (
                      <span className="text-xs text-gray-400" title={r.cooldown_reason ?? ""}>{t("pool.cooldown")}</span>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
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
