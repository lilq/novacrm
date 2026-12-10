/** P07 客户列表：+ 新建客户（直连建档，不经线索立项）。 */
import { Button, Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtDate } from "@/i18n";

interface Customer { id: number; customer_code: string; customer_name: string; owner_user_id: number | null; mobile_mask: string | null; last_time: string | null }

export default function Customers() {
  const { t } = useTranslation();
  const [keyword, setKeyword] = useState("");
  const [showNew, setShowNew] = useState(false);
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: ["customers", keyword],
    queryFn: () => api.get<Customer[]>(`/customers?keyword=${encodeURIComponent(keyword)}`),
  });
  const create = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.post("/customers", payload),
    onSuccess: () => { setShowNew(false); qc.invalidateQueries({ queryKey: ["customers"] }); },
  });

  return (
    <div className="space-y-4">
      <div className="flex justify-between">
        <h2 className="text-lg font-semibold">{t("customers.title")}</h2>
        <div className="flex gap-2">
          <Input className="w-56" placeholder={t("customers.searchPlaceholder")} value={keyword} onChange={(e) => setKeyword(e.target.value)} />
          <Button onClick={() => setShowNew(true)}>{t("customers.new")}</Button>
        </div>
      </div>
      <div className="bg-background rounded-lg shadow overflow-hidden">
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow>
              <TableHead className="text-left px-4 py-2.5">{t("customers.col.code")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("customers.col.name")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("customers.col.owner")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("customers.col.mobile")}</TableHead>
              <TableHead className="text-left px-4 py-2.5">{t("customers.col.lastFollow")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {(data?.data ?? []).map((c) => (
              <TableRow key={c.id} className="border-t hover:bg-secondary">
                <TableCell className="px-4 py-2.5 text-muted-foreground">{c.customer_code}</TableCell>
                <TableCell className="px-4 py-2.5"><Link to={`/customers/${c.id}`} className="hover:text-primary">{c.customer_name}</Link></TableCell>
                <TableCell className="px-4 py-2.5 text-muted-foreground">{c.owner_user_id ?? "-"}</TableCell>
                <TableCell className="px-4 py-2.5">{c.mobile_mask ?? "-"}</TableCell>
                <TableCell className="px-4 py-2.5 text-muted-foreground">{fmtDate(c.last_time)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {isLoading && <div className="p-4 text-sm text-gray-400">{t("common.loading")}</div>}
        {!isLoading && !data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">{t("customers.emptyHint")}</div>}
      </div>

      {showNew && (
        <Modal onClose={() => setShowNew(false)} title={t("customers.new")}>
          <CustomerForm onSubmit={(p) => create.mutate(p)} submitting={create.isPending} error={create.error instanceof Error ? create.error.message : null} />
        </Modal>
      )}
    </div>
  );
}

export function CustomerForm({ onSubmit, submitting, error }: { onSubmit: (p: Record<string, unknown>) => void; submitting: boolean; error: string | null }) {
  const { t } = useTranslation();
  const [form, setForm] = useState({ customer_name: "", social_credit_code: "", mobile: "", address: "" });
  return (
    <>
      {error && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{error}</div>}
      <Input placeholder={t("customers.form.name")} value={form.customer_name} onChange={(e) => setForm({ ...form, customer_name: e.target.value })} />
      <Input placeholder={t("customers.form.scc")} value={form.social_credit_code} onChange={(e) => setForm({ ...form, social_credit_code: e.target.value })} />
      <Input placeholder={t("customers.form.mobile")} value={form.mobile} onChange={(e) => setForm({ ...form, mobile: e.target.value })} />
      <Input placeholder={t("customers.form.address")} value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} />
      <div className="flex justify-end gap-2 pt-2">
        <Button type="button" onClick={() => undefined} className="px-4 py-1.5 text-sm border rounded hidden" />
        <Button disabled={!form.customer_name || submitting}
          onClick={() => onSubmit({ ...form, mobile: form.mobile || null, social_credit_code: form.social_credit_code || null, address: form.address || null })}>
          {submitting ? t("common.loading") : t("common.create")}
        </Button>
      </div>
    </>
  );
}

export function Modal({ title, children, onClose }: { title: string; children: React.ReactNode; onClose: () => void }) {
  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-background rounded-lg p-6 w-96 space-y-3" onClick={(e) => e.stopPropagation()}>
        <h3 className="font-medium">{title}</h3>
        {children}
      </div>
    </div>
  );
}
