/** P49 字段与流程（I0：阶段流程展示；字段策略 I5，AI 配置 I5）。 */
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";

interface Stage { id: number; code: string; name: string; rate: number; order_num: number; is_terminal: boolean; end_type: number | null }
interface Template { id: number; code: string; name: string; source: string }

const BUILTIN_FIELDS = [
  { obj: "lead", fields: "lead_unique_code / project_name / source_type / intent_amount / contact(3col) / tender_code / estimate_bid_date / status / ext(jsonb)" },
  { obj: "customer", fields: "customer_code / customer_name / social_credit_code / enterprise_category / owner_user_id / mobile(3col) / region / protect_until / ext(jsonb)" },
  { obj: "opportunity", fields: "project_name / customer_id / stage_code / win_rate / estimate_amount / bidding_type / end_type / collision_status / ext(jsonb)" },
  { obj: "task", fields: "title / owner_user_id / deadline / related / status / complete_note" },
];
const END_TYPE_KEYS = ["", "won", "lost", "closed"];

export default function FieldsFlow() {
  const { t } = useTranslation();
  const template = useQuery({ queryKey: ["template"], queryFn: () => api.get<Template>("/fields-flow/template") });
  const stages = useQuery({ queryKey: ["stages"], queryFn: () => api.get<Stage[]>("/fields-flow/stages") });

  return (
    <div className="space-y-4 max-w-4xl">
      <h2 className="text-lg font-semibold">{t("fieldsFlow.title")}</h2>
      <div className="bg-background rounded-lg shadow p-5">
        <div className="text-sm font-medium mb-1">{t("fieldsFlow.stageTemplate")}</div>
        {template.data?.data && (
          <div className="text-xs text-gray-400 mb-3">
            {t("fieldsFlow.templateNote")} · {template.data.data.name}（{template.data.data.code}）· {template.data.data.source}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          {(stages.data?.data ?? []).map((s, i) => (
            <div key={s.code} className="flex items-center gap-2">
              {i > 0 && <span className="text-muted-foreground">→</span>}
              <div className={`px-3 py-1.5 text-sm rounded border ${s.is_terminal ? "border-border bg-secondary text-muted-foreground" : "border-blue-200 bg-blue-50"}`}>
                <div>{s.name}</div>
                <div className="text-xs text-gray-400">{s.rate}%{s.is_terminal && s.end_type ? ` · ${t(`opportunities.endType.${END_TYPE_KEYS[s.end_type]}`)}` : ""}</div>
              </div>
            </div>
          ))}
        </div>
        <div className="text-xs text-gray-400 mt-3">{t("fieldsFlow.systemDrivenNote")}</div>
      </div>
      <div className="bg-background rounded-lg shadow p-5">
        <div className="text-sm font-medium mb-2">{t("fieldsFlow.builtinFields")}</div>
        {BUILTIN_FIELDS.map((f) => (
          <div key={f.obj} className="py-2 border-b last:border-0 text-sm">
            <div className="font-medium text-foreground">{f.obj}</div>
            <div className="text-xs text-muted-foreground mt-0.5 font-mono">{f.fields}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
