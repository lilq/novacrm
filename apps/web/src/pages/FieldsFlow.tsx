/** P49 字段与流程（I0：阶段流程展示；字段策略 I5，AI 配置 I5）。 */
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";

interface Stage { id: number; code: string; name: string; rate: number; order_num: number; is_terminal: boolean; end_type: number | null }
interface Template { id: number; code: string; name: string; source: string }

const BUILTIN_FIELDS = [
  { obj: "线索", fields: "lead_unique_code / project_name / source_type / intent_amount / 联系人(三列制) / tender_code / estimate_bid_date / status / ext(jsonb)" },
  { obj: "客户", fields: "customer_code / customer_name / social_credit_code / enterprise_category / owner_user_id / 联系方式(三列制) / region / protect_until / ext(jsonb)" },
  { obj: "商机", fields: "project_name / customer_id / stage_code / win_rate / estimate_amount / bidding_type / end_type / collision_status / ext(jsonb)" },
  { obj: "任务", fields: "title / owner_user_id / deadline / related / status / complete_note" },
];

export default function FieldsFlow() {
  const template = useQuery({ queryKey: ["template"], queryFn: () => api.get<Template>("/fields-flow/template") });
  const stages = useQuery({ queryKey: ["stages"], queryFn: () => api.get<Stage[]>("/fields-flow/stages") });

  return (
    <div className="space-y-4 max-w-4xl">
      <h2 className="text-lg font-semibold">字段与流程</h2>
      <div className="bg-white rounded-lg shadow p-5">
        <div className="text-sm font-medium mb-1">商机阶段流程</div>
        {template.data?.data && (
          <div className="text-xs text-gray-400 mb-3">
            模板：{template.data.data.name}（{template.data.data.code}）· 来源 {template.data.data.source} · 租户可复制改造（I5 开放编辑）
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          {(stages.data?.data ?? []).map((s, i) => (
            <div key={s.code} className="flex items-center gap-2">
              {i > 0 && <span className="text-gray-300">→</span>}
              <div className={`px-3 py-1.5 text-sm rounded border ${s.is_terminal ? "border-gray-300 bg-gray-50 text-gray-500" : "border-blue-200 bg-blue-50"}`}>
                <div>{s.name}</div>
                <div className="text-xs text-gray-400">{s.rate}%{s.is_terminal && s.end_type ? ` · ${["", "赢单", "输单", "关闭"][s.end_type]}` : ""}</div>
              </div>
            </div>
          ))}
        </div>
        <div className="text-xs text-gray-400 mt-3">system_driven 阶段（只能由规则联动进入）随行业包启用；auto_from 由 rules/ 执行，AI 关闭时照常运行。</div>
      </div>
      <div className="bg-white rounded-lg shadow p-5">
        <div className="text-sm font-medium mb-2">内置字段清单（自定义字段 ext jsonb + 字段级策略随 I5/I7 落地）</div>
        {BUILTIN_FIELDS.map((f) => (
          <div key={f.obj} className="py-2 border-b last:border-0 text-sm">
            <div className="font-medium text-gray-700">{f.obj}</div>
            <div className="text-xs text-gray-500 mt-0.5 font-mono">{f.fields}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
