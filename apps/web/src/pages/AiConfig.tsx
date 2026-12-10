/** P50 公海规则与 AI 配置（I5 首次）：公海规则展示（变更走 config.write Plan 随批次）、
 * AI 开关（flags）、撤销窗口（72h 可配 24h–7d，当前展示默认值）、强值保护字段清单〔R41〕。 */
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";

interface PoolRule { name: string; value: string }

export default function AiConfig() {
  const flags = useQuery({
    queryKey: ["p50-flags"],
    queryFn: async () => {
      const keys = ["ff_rag", "ff_tools", "ff_auto_write", "ff_observe_shadow", "ff_daily_brief", "ff_pool_rules", "ff_commerce"];
      const out: Record<string, boolean> = {};
      for (const k of keys) {
        try {
          const r = await api.get<{ enabled: boolean }[]>(`/flags?flag_key=${k}`);
          out[k] = r.data?.[0]?.enabled ?? false;
        } catch { out[k] = false; }
      }
      return out;
    },
  });

  const poolRules: PoolRule[] = [
    { name: "待处理自动回收", value: "3 天未跟进入池" },
    { name: "跟进中自动回收", value: "15 天未更新入池" },
    { name: "客户自动回收", value: "30 天无跟进入池（进行中项目豁免）" },
    { name: "退池冷却期", value: "原负责人 7 天" },
    { name: "在手上限", value: "50 条" },
  ];
  const protectedFields = ["金额（estimate_amount）", "预计投标时间", "负责人（owner_user_id）", "决策角色", "客户统一社会信用代码"];

  return (
    <div className="space-y-5 max-w-3xl">
      <h2 className="text-lg font-semibold">公海规则与 AI 配置 <span className="text-xs text-gray-400 font-normal">P50 · 配置变更由 A9 走 config.write Plan（人确认生效）</span></h2>

      <div className="bg-background rounded-lg shadow p-4 space-y-1.5">
        <div className="text-sm font-medium text-muted-foreground mb-1">公海规则（规则引擎确定性执行；变更走 Plan）</div>
        {poolRules.map((r) => (
          <div key={r.name} className="text-sm flex justify-between border-b last:border-0 py-1">
            <span className="text-muted-foreground">{r.name}</span>
            <span className="text-foreground">{r.value}</span>
          </div>
        ))}
        <div className="text-[10px] text-gray-400 mt-1">规则的修改入口走 config.write Plan（A9 配置管家起草 → 确认人生效），直接编辑随批次开放。</div>
      </div>

      <div className="bg-background rounded-lg shadow p-4 space-y-2">
        <div className="text-sm font-medium text-muted-foreground">AI 能力开关（租户级；Settings 页同源）</div>
        <div className="grid grid-cols-2 gap-2 text-sm">
          {Object.entries(flags.data ?? {}).map(([k, on]) => (
            <div key={k} className="flex justify-between border rounded px-3 py-1.5">
              <span className="font-mono text-xs">{k}</span>
              <span className={`text-xs rounded px-1.5 py-0.5 ${on ? "bg-green-100 text-green-700" : "bg-secondary text-gray-400"}`}>
                {on ? "开启" : "关闭"}
              </span>
            </div>
          ))}
        </div>
        <div className="text-[10px] text-gray-400">ff_auto_write 的开启有 GATE-2 机检把关（observe 窗口未跑满返回 GATE2.NOT_SATISFIED 并留痕审计）。</div>
      </div>

      <div className="bg-background rounded-lg shadow p-4 space-y-1.5">
        <div className="text-sm font-medium text-muted-foreground">撤销窗口（G2-3）</div>
        <div className="text-sm text-foreground">默认 72 小时（租户可配 24h–7d）；窗口内对 auto_applied 卡片提供「撤销」；
          过期 UNDO.EXPIRED、对象已发生后续变更 UNDO.CONFLICT（不可撤销：任务已完成/字段被再改）。</div>
      </div>

      <div className="bg-background rounded-lg shadow p-4 space-y-1.5">
        <div className="text-sm font-medium text-muted-foreground">强值保护字段（〔R41〕命中 → AI 写降级建议卡）</div>
        <div className="flex flex-wrap gap-2">
          {protectedFields.map((f) => (
            <span key={f} className="text-xs bg-purple-50 text-purple-700 rounded px-2 py-0.5">{f}</span>
          ))}
        </div>
      </div>
    </div>
  );
}
