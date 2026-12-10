/** P03 线索列表（I2 加场景筛选深度）。 */
import { Button, Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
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
            <Button key={sc.key} onClick={() => setScene(sc.key)}
              className={`px-3 py-1.5 text-sm rounded ${scene === sc.key ? "bg-primary text-white" : "bg-background border hover:bg-secondary"}`}>
              {t(sc.labelKey)}
            </Button>
          ))}
        </div>
        <div className="flex gap-2">
          <Input className="border rounded px-3 py-1.5 text-sm w-56" placeholder={t("leads.searchPlaceholder")} value={keyword} onChange={(e) => setKeyword(e.target.value)} />
          <Button onClick={() => setShowNew(true)}>{t("leads.new")}</Button>
        </div>
      </div>

      <div className="bg-background rounded-lg shadow overflow-hidden">
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow>
              <TableHead className="text-left px-4 py-2.5">{t("leads.col.code")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("leads.col.name")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("leads.col.status")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("leads.col.contact")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("leads.col.tenderCode")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("leads.col.lastFollow")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {(data?.data ?? []).map((l) => (
              <TableRow key={l.id} className="border-t hover:bg-secondary">
                <TableCell className="px-4 py-2.5 text-muted-foreground">{l.lead_unique_code}</TableCell>
                <TableCell className="px-4 py-2.5">
                  <Link to={`/leads/${l.id}`} className="hover:text-primary">
                    {l.stale && <span className="text-destructive mr-1" title={t("leads.staleMark")}>●</span>}
                    {l.project_name}
                  </Link>
                </TableCell>
                <TableCell className="px-4 py-2.5">{t(`leads.status.${LEAD_STATUS_KEYS[l.status]}`)}</TableCell>
                <TableCell className="px-4 py-2.5">{l.contact_name ?? "-"} {l.contact_mobile_mask ?? ""}</TableCell>
                <TableCell className="px-4 py-2.5 text-muted-foreground">{l.tender_code ?? "-"}</TableCell>
                <TableCell className="px-4 py-2.5 text-muted-foreground">{fmtDate(l.last_time)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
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
      <div className="bg-background rounded-lg p-6 w-[480px] space-y-3" onClick={(e) => e.stopPropagation()}>
        <h3 className="font-medium">{t("leads.new")}</h3>
        <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("leads.form.name")} value={form.project_name} onChange={(e) => setForm({ ...form, project_name: e.target.value })} />
        <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("leads.form.contactName")} value={form.contact_name} onChange={(e) => setForm({ ...form, contact_name: e.target.value })} />
        <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("leads.form.contactMobile")} value={form.contact_mobile} onChange={(e) => setForm({ ...form, contact_mobile: e.target.value })} />
        <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("leads.form.tenderCode")} value={form.tender_code} onChange={(e) => setForm({ ...form, tender_code: e.target.value })} />
        <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("leads.form.intentAmount")} type="number" value={form.intent_amount} onChange={(e) => setForm({ ...form, intent_amount: e.target.value })} />
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="outline" onClick={onClose}>{t("common.cancel")}</Button>
          <Button disabled={!form.project_name} onClick={() => onSubmit({ ...form, intent_amount: form.intent_amount ? Number(form.intent_amount) : null })}>
            {t("common.create")}
          </Button>
        </div>
      </div>
    </div>
  );
}
