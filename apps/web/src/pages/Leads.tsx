/** P03 线索列表（I2 加场景筛选深度）。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtDate } from "@/i18n";

interface Lead {
  id: number; lead_unique_code: string; project_name: string; source_type: number;
  status: number; contact_name: string | null; contact_mobile_mask: string | null;
  tender_code: string | null; stale: boolean; last_time: string | null;
}

const LEAD_STATUS_KEYS = ["pending", "following", "nurture", "established", "invalid"];
const SCENES = [
  { key: "", labelKey: "common.all" },
  { key: "pending", labelKey: "leads.scenes.pending" },
  { key: "following", labelKey: "leads.scenes.following" },
  { key: "nurture", labelKey: "leads.scenes.nurture" },
  { key: "stale", labelKey: "leads.scenes.stale" },
];

export default function Leads() {
  const { t } = useTranslation();
  const [scene, setScene] = useState("");
  const [keyword, setKeyword] = useState("");
  const [showNew, setShowNew] = useState(false);
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: ["leads", scene, keyword],
    queryFn: () => api.get<Lead[]>(`/leads?scene=${scene}&keyword=${encodeURIComponent(keyword)}`),
  });

  const create = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.post("/leads", payload),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["leads"] }); setShowNew(false); },
  });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex gap-2">
          {SCENES.map((sc) => (
            <button key={sc.key} onClick={() => setScene(sc.key)}
              className={`px-3 py-1.5 text-sm rounded ${scene === sc.key ? "bg-blue-600 text-white" : "bg-white border hover:bg-gray-50"}`}>
              {t(sc.labelKey)}
            </button>
          ))}
        </div>
        <div className="flex gap-2">
          <input className="border rounded px-3 py-1.5 text-sm w-56" placeholder={t("leads.searchPlaceholder")} value={keyword} onChange={(e) => setKeyword(e.target.value)} />
          <button onClick={() => setShowNew(true)} className="bg-blue-600 text-white rounded px-4 py-1.5 text-sm">{t("leads.new")}</button>
        </div>
      </div>

      <div className="bg-white rounded-lg shadow overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr>
              <th className="text-left px-4 py-2.5">{t("leads.col.code")}</th>
              <th className="text-left px-4 py-2.5">{t("leads.col.name")}</th>
              <th className="text-left px-4 py-2.5">{t("leads.col.status")}</th>
              <th className="text-left px-4 py-2.5">{t("leads.col.contact")}</th>
              <th className="text-left px-4 py-2.5">{t("leads.col.tenderCode")}</th>
              <th className="text-left px-4 py-2.5">{t("leads.col.lastFollow")}</th>
            </tr>
          </thead>
          <tbody>
            {(data?.data ?? []).map((l) => (
              <tr key={l.id} className="border-t hover:bg-gray-50">
                <td className="px-4 py-2.5 text-gray-500">{l.lead_unique_code}</td>
                <td className="px-4 py-2.5">
                  <Link to={`/leads/${l.id}`} className="hover:text-blue-600">
                    {l.stale && <span className="text-red-500 mr-1" title={t("leads.staleMark")}>●</span>}
                    {l.project_name}
                  </Link>
                </td>
                <td className="px-4 py-2.5">{t(`leads.status.${LEAD_STATUS_KEYS[l.status]}`)}</td>
                <td className="px-4 py-2.5">{l.contact_name ?? "-"} {l.contact_mobile_mask ?? ""}</td>
                <td className="px-4 py-2.5 text-gray-500">{l.tender_code ?? "-"}</td>
                <td className="px-4 py-2.5 text-gray-500">{fmtDate(l.last_time)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {isLoading && <div className="p-4 text-sm text-gray-400">{t("common.loading")}</div>}
        {!isLoading && !data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">{t("common.empty")}</div>}
      </div>

      {showNew && <NewLeadDialog onClose={() => setShowNew(false)} onSubmit={(p) => create.mutate(p)} />}
    </div>
  );
}

function NewLeadDialog({ onClose, onSubmit }: { onClose: () => void; onSubmit: (p: Record<string, unknown>) => void }) {
  const { t } = useTranslation();
  const [form, setForm] = useState({ project_name: "", contact_name: "", contact_mobile: "", tender_code: "", intent_amount: "" });
  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-white rounded-lg p-6 w-[480px] space-y-3" onClick={(e) => e.stopPropagation()}>
        <h3 className="font-medium">{t("leads.new")}</h3>
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("leads.form.name")} value={form.project_name} onChange={(e) => setForm({ ...form, project_name: e.target.value })} />
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("leads.form.contactName")} value={form.contact_name} onChange={(e) => setForm({ ...form, contact_name: e.target.value })} />
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("leads.form.contactMobile")} value={form.contact_mobile} onChange={(e) => setForm({ ...form, contact_mobile: e.target.value })} />
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("leads.form.tenderCode")} value={form.tender_code} onChange={(e) => setForm({ ...form, tender_code: e.target.value })} />
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("leads.form.intentAmount")} type="number" value={form.intent_amount} onChange={(e) => setForm({ ...form, intent_amount: e.target.value })} />
        <div className="flex justify-end gap-2 pt-2">
          <button onClick={onClose} className="px-4 py-1.5 text-sm border rounded">{t("common.cancel")}</button>
          <button disabled={!form.project_name} onClick={() => onSubmit({ ...form, intent_amount: form.intent_amount ? Number(form.intent_amount) : null })}
            className="px-4 py-1.5 text-sm bg-blue-600 text-white rounded disabled:opacity-50">{t("common.create")}</button>
        </div>
      </div>
    </div>
  );
}
