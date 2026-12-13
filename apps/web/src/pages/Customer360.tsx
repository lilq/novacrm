/** P08 客户 360：客户 + 联系人 + 商机 + 时间线。 */
import { Button, Input } from "@/components/ui";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useGeoLocation } from "@/hooks/useGeoLocation";
import { api } from "@/api/client";
import { fmtTime, fmtDate } from "@/i18n";
import { Modal } from "./Customers";
import { MemoryPanel } from "./MemoryPanel";
import { AiBadge, DegradedNotice, SourcePanel } from "./aiui";

/** C-R07 客户 360 AI 画像卡：确定性事实包 → LLM 摘要（可重算；AI 标识 + 引用键）。 */
function AiProfileCard({ customerId }: { customerId: string }) {
  const [open, setOpen] = useState(false);
  type Profile = { summary: string; risks: { point: string; evidence_key: string | null }[]; next_step: string;
                   factpack: Record<string, unknown>; ai_generated: boolean };
  const gen = useMutation({
    mutationFn: () => api.post<Profile>(`/customers/${customerId}/ai-profile`),
  });
  if (!open) {
    return (
      <Button onClick={() => { setOpen(true); gen.mutate(); }} className="text-xs text-indigo-600 hover:underline">
        ✦ 生成 AI 画像（C-R07）
      </Button>
    );
  }
  const d = gen.data?.data;
  const rows = d ? Object.entries(d.factpack).map(([k, v]) => ({
    label: k, value: typeof v === "object" ? JSON.stringify(v) : String(v),
  })) : [];
  return (
    <div data-testid="ai-profile-card" className="rounded border border-indigo-100 bg-indigo-50/40 p-3 text-sm space-y-2">
      <div className="flex items-center gap-2">
        <AiBadge />
        <span className="text-xs text-gray-400">判断由模型、事实数字为系统聚合 · 可重算</span>
        <Button onClick={() => gen.mutate()} disabled={gen.isPending} className="ml-auto text-xs text-indigo-600 hover:underline">
          {gen.isPending ? "生成中…" : "重新生成"}
        </Button>
        <Button onClick={() => setOpen(false)} className="text-xs text-gray-400">收起</Button>
      </div>
      {gen.isPending && <div className="text-xs text-gray-400">AI 画像生成中…</div>}
      {gen.error instanceof Error && <DegradedNotice reason={gen.error.message} fallbackNote="稍后重试；画像不影响任何人工录入数据" />}
      {d && (
        <>
          <div className="text-foreground">{d.summary}</div>
          {d.risks?.length > 0 && (
            <ul className="space-y-1 text-xs">
              {d.risks.map((r, i) => (
                <li key={i} className="flex items-start gap-1.5">
                  <span className="text-amber-600">⚠</span>
                  <span className="text-foreground">{r.point}</span>
                  {r.evidence_key && <span className="text-gray-400">（依据：{r.evidence_key}）</span>}
                </li>
              ))}
            </ul>
          )}
          {d.next_step && <div className="text-xs text-muted-foreground">下一步建议：{d.next_step}</div>}
          <SourcePanel rows={rows.slice(0, 8)} />
        </>
      )}
    </div>
  );
}

interface Customer360Data {
  customer: { id: number; customer_name: string; customer_code: string; social_credit_code: string | null; owner_user_id: number | null; mobile_mask: string | null; address: string | null; last_time: string | null };
  contacts: { id: number; name: string; mobile_mask: string | null; is_primary: boolean }[];
  opportunities: { id: number; project_name: string; stage_code: string | null; estimate_amount: number | null; end_type: number | null }[];
  timeline: { id: number; category: string | null; content: string | null; time: string }[];
}

interface InfluenceContact {
  contact_id: number; name: string; post: string | null; decision_role: number | null;
  is_primary: boolean; score: number; components: Record<string, number>;
  reasons: string[]; rank: number; share: number;
}
interface InfluenceData { contacts: InfluenceContact[]; gaps: string[]; version: string }
const ROLE_LABEL: Record<number, string> = { 1: "决策者", 2: "影响者", 3: "使用者", 4: "把关者" };

const END_TYPE_KEYS = ["", "won", "lost", "closed"];

export default function Customer360() {
  const { t } = useTranslation();
  const { id } = useParams();
  const qc = useQueryClient();
  const [follow, setFollow] = useState("");
  const { geo, locate } = useGeoLocation();
  const { data, isLoading } = useQuery({ queryKey: ["customer", id], queryFn: () => api.get<Customer360Data>(`/customers/${id}`) });
  const influence = useQuery({
    queryKey: ["customer-influence", id],
    queryFn: () => api.get<InfluenceData>(`/insights/governance/customers/${id}/contacts/influence`),
    retry: false,
    enabled: !!id,
  });
  const addFollow = useMutation({
    mutationFn: () => api.post("/activities", { lng: geo.lat && geo.lng ? geo.lng : null, lat: geo.lat && geo.lng ? geo.lat : null, location_text: geo.lat && geo.lng ? `${geo.lat.toFixed(5)}, ${geo.lng.toFixed(5)}` : null, activity_type: 2, activity_type_id: id, content: follow }),
    onSuccess: () => { setFollow(""); qc.invalidateQueries({ queryKey: ["customer", id] }); },
  });
  const [showNewOpp, setShowNewOpp] = useState(false);
  const [showNewContact, setShowNewContact] = useState(false);
  const [oppForm, setOppForm] = useState({ project_name: "", estimate_amount: "", estimate_bid_date: "", tender_code: "" });
  const [contactForm, setContactForm] = useState({ name: "", mobile: "", post: "" });
  const createOpp = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.post("/opportunities", { ...payload, customer_id: id }),  // id 字符串透传（bigint 安全）
    onSuccess: () => { setShowNewOpp(false); qc.invalidateQueries({ queryKey: ["customer", id] }); },
  });
  const createContact = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.post(`/customers/${id}/contacts`, payload),
    onSuccess: () => { setShowNewContact(false); qc.invalidateQueries({ queryKey: ["customer", id] }); },
  });
  if (isLoading) return <div className="text-sm text-gray-400">{t("common.loading")}</div>;
  const d = data?.data;
  const infl = influence.data?.data;
  if (!d) return <div className="text-sm text-gray-400">{t("common.notFound")}</div>;

  return (
    <div className="space-y-4 max-w-4xl">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">{d.customer.customer_name} <span className="text-sm text-gray-400 ml-2">{d.customer.customer_code}</span></h2>
        <Link to="/customers" className="text-sm text-muted-foreground hover:text-primary">{t("common.back")}</Link>
      </div>
      <div className="bg-background rounded-lg shadow p-5 grid grid-cols-3 gap-y-3 text-sm">
        <Field label={t("customers.col.owner")} value={d.customer.owner_user_id ?? "-"} />
        <Field label={t("customers.col.mobile")} value={d.customer.mobile_mask ?? "-"} />
        <Field label={t("customers.detail.scc")} value={d.customer.social_credit_code ?? "-"} />
        <Field label={t("customers.detail.address")} value={d.customer.address ?? "-"} />
        <Field label={t("customers.col.lastFollow")} value={fmtDate(d.customer.last_time)} />
      </div>
      <div className="grid grid-cols-2 gap-4">
        <Card title={
          <span className="flex items-center justify-between">
            <span>{`${t("customers.detail.contacts")}（${d.contacts.length}）`}</span>
            <Button onClick={() => setShowNewContact(true)} className="text-xs bg-primary text-white rounded px-2 py-1">{t("customers.detail.newContact")}</Button>
          </span>
        }>
          {d.contacts.map((c) => (
            <div key={c.id} className="flex justify-between py-1.5 border-b last:border-0 text-sm">
              <span>{c.is_primary && <span className="text-primary mr-1">{t("customers.detail.primary")}</span>}{c.name}</span>
              <span className="text-muted-foreground">{c.mobile_mask ?? ""}</span>
            </div>
          ))}
        </Card>
        <Card title={
          <span className="flex items-center justify-between">
            <span>{`${t("customers.detail.opportunities")}（${d.opportunities.length}）`}</span>
            <Button onClick={() => setShowNewOpp(true)} className="text-xs bg-primary text-white rounded px-2 py-1">{t("customers.detail.newOpp")}</Button>
          </span>
        }>
          {d.opportunities.map((o) => (
            <Link key={o.id} to={`/opportunities/${o.id}`} className="flex justify-between py-1.5 border-b last:border-0 text-sm hover:text-primary">
              <span>{o.project_name}</span>
              <span className="text-gray-400">{o.stage_code ?? "-"}{o.end_type != null ? `（${t(`opportunities.endType.${END_TYPE_KEYS[o.end_type]}`)}）` : ""}</span>
            </Link>
          ))}
        </Card>
      </div>
      {!!infl?.contacts?.length && (
        <Card title="关键人影响力（AI 洞察）">
          <div className="space-y-2">
            {infl.contacts.map((c) => (
              <div key={c.contact_id} className="flex items-start justify-between gap-3 py-1.5 border-b last:border-0 text-sm">
                <div className="min-w-0">
                  <div className="font-medium">
                    #{c.rank} {c.name}
                    {c.is_primary && <span className="text-primary text-xs ml-1">主联系人</span>}
                    <span className="text-xs text-muted-foreground ml-2">{ROLE_LABEL[c.decision_role ?? 0] ?? "角色未知"}</span>
                  </div>
                  <div className="text-xs text-muted-foreground mt-0.5">{c.reasons.join(" · ")}</div>
                </div>
                <div className="text-right shrink-0">
                  <div className="font-medium">{c.score.toFixed(2)}</div>
                  <div className="text-xs text-muted-foreground">份额 {(c.share * 100).toFixed(0)}%</div>
                </div>
              </div>
            ))}
            {!!infl.gaps.length && (
              <div className="text-xs text-amber-600">决策链缺口：{infl.gaps.join("、")}</div>
            )}
          </div>
        </Card>
      )}
      <Card title="跟进记录">
        <div className="flex gap-2 mb-3">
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
      </Card>
      <Card title={t("customers.detail.timeline")}>
        {d.timeline.map((tm) => (
          <div key={tm.id} className="py-2 border-b last:border-0 text-sm">
            <div className="text-foreground">{tm.content}</div>
            <div className="text-xs text-gray-400">{fmtTime(tm.time)} · {tm.category}</div>
          </div>
        ))}
        {!d.timeline.length && <div className="text-sm text-gray-400 py-2">{t("common.noRecords")}</div>}
      </Card>

      {showNewOpp && (
        <Modal title={t("customers.detail.newOpp")} onClose={() => setShowNewOpp(false)}>
          {createOpp.error instanceof Error && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{createOpp.error.message}</div>}
          <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("customers.form.oppName")} value={oppForm.project_name} onChange={(e) => setOppForm({ ...oppForm, project_name: e.target.value })} />
          <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("leads.form.intentAmount")} type="number" value={oppForm.estimate_amount} onChange={(e) => setOppForm({ ...oppForm, estimate_amount: e.target.value })} />
          <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("leads.col.tenderCode")} value={oppForm.tender_code} onChange={(e) => setOppForm({ ...oppForm, tender_code: e.target.value })} />
          <div className="flex justify-end gap-2 pt-2">
            <Button onClick={() => setShowNewOpp(false)} className="px-4 py-1.5 text-sm border rounded">{t("common.cancel")}</Button>
            <Button disabled={!oppForm.project_name || createOpp.isPending}
              onClick={() => createOpp.mutate({ ...oppForm, estimate_amount: oppForm.estimate_amount ? Number(oppForm.estimate_amount) : null })}
              className="px-4 py-1.5 text-sm bg-primary text-white rounded disabled:opacity-50">{t("common.create")}</Button>
          </div>
        </Modal>
      )}
      {showNewContact && (
        <Modal title={t("customers.detail.newContact")} onClose={() => setShowNewContact(false)}>
          {createContact.error instanceof Error && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{createContact.error.message}</div>}
          <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("customers.form.contactName")} value={contactForm.name} onChange={(e) => setContactForm({ ...contactForm, name: e.target.value })} />
          <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("customers.form.mobile")} value={contactForm.mobile} onChange={(e) => setContactForm({ ...contactForm, mobile: e.target.value })} />
          <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("customers.form.post")} value={contactForm.post} onChange={(e) => setContactForm({ ...contactForm, post: e.target.value })} />
          <div className="flex justify-end gap-2 pt-2">
            <Button onClick={() => setShowNewContact(false)} className="px-4 py-1.5 text-sm border rounded">{t("common.cancel")}</Button>
            <Button disabled={!contactForm.name || createContact.isPending}
              onClick={() => createContact.mutate({ ...contactForm, mobile: contactForm.mobile || null })}
              className="px-4 py-1.5 text-sm bg-primary text-white rounded disabled:opacity-50">{t("common.create")}</Button>
          </div>
        </Modal>
      )}

      {/* I7：「AI 记住的」——锚定到该客户的偏好/承诺（历史参考，不参与授权判断） */}
      {id && <AiProfileCard customerId={id} />}
      {id && <MemoryPanel anchorType="customer" anchorId={id} />}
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

function Card({ title, children }: { title: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="bg-background rounded-lg shadow p-4">
      <div className="text-sm font-medium mb-2">{title}</div>
      {children}
    </div>
  );
}
