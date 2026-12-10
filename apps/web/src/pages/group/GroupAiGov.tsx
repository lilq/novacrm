/** P64 集团 AI 治理（I7）：管辖范围内各子公司的 AI 使用与开关状态——**只出汇总**。
 * 不下钻对话/提示词明细，也不读取任何记忆（集团视图不读记忆）；每次访问逐次审计。 */
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { isGroupManager, useMe } from "../../hooks/useMe";
import { fmtTime } from "@/i18n";
import { Badge, CARD, Empty, PageHead, TD, TH } from "../i7ui";
import { GroupGate } from "./GroupGate";

interface Usage { tenant_id: string; runs: number; failed: number; degraded: number; tokens_in: number; tokens_out: number; cost: number; last_run_at: string | null }
interface Gov {
  tenants: { tenant_id: string; name: string }[];
  usage: Usage[];
  flags: { tenant_id: string; flag_key: string; enabled: boolean }[];
  totals: { runs: number; failed: number; degraded: number; tokens_in: number; tokens_out: number; cost: number } | null;
  window_days: number;
  flag_keys: string[];
  empty_reason?: string;
}

const FLAG_LABELS: Record<string, string> = {
  ff_auto_write: "自动执行", ff_kill_switch: "全局止血", ff_memory: "记忆", ff_nl2sql: "AI 问数", ff_tools: "AI 工具助手", ff_local_only: "仅本地推理",
};
// 显示「开启」才有意义的开关；仅本地推理/全局止血为开启态时用警示色
const WARN_ON = new Set(["ff_kill_switch"]);

export default function GroupAiGov() {
  const me = useMe();
  const q = useQuery({ queryKey: ["group-ai-governance"], queryFn: () => api.get<Gov>("/group/ai-governance"), enabled: !!me.data && isGroupManager(me.data) });
  const d = q.data?.data;
  return (
    <GroupGate roles={["manager"]}>
      <div className="space-y-4">
        <PageHead page="P64" title="集团 AI 治理" desc="各子公司近 30 天的 AI 使用与关键开关状态。只出汇总数，不含任何对话、提示词或记忆内容。" />
        {q.isLoading && <div className="text-sm text-gray-400">加载中…</div>}
        {q.isError && <Empty text={q.error instanceof Error ? q.error.message : "集团 AI 治理不可用"} />}
        {d?.empty_reason && <Empty text={d.empty_reason} />}
        {d && !d.empty_reason && (
          <>
            {d.totals && (
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                <div className={`${CARD} p-4`}><div className="text-xs text-muted-foreground">近 {d.window_days} 天 AI 运行</div><div className="text-2xl font-semibold">{d.totals.runs}</div></div>
                <div className={`${CARD} p-4`}><div className="text-xs text-muted-foreground">失败</div><div className="text-2xl font-semibold">{d.totals.failed}</div>
                  <div className="text-xs text-muted-foreground">{d.totals.runs ? `失败率 ${((d.totals.failed / d.totals.runs) * 100).toFixed(1)}%` : "-"}</div></div>
                <div className={`${CARD} p-4`}><div className="text-xs text-muted-foreground">降级运行</div><div className="text-2xl font-semibold">{d.totals.degraded}</div></div>
                <div className={`${CARD} p-4`}><div className="text-xs text-muted-foreground">Token（入 / 出）</div><div className="text-lg font-semibold">{d.totals.tokens_in} / {d.totals.tokens_out}</div>
                  <div className="text-xs text-muted-foreground">成本 {Number(d.totals.cost).toFixed(2)}</div></div>
              </div>
            )}
            <div className={`${CARD} overflow-hidden`}>
              <Table className="w-full text-sm">
                <TableHeader className="bg-secondary text-muted-foreground">
                  <TableRow><TableHead className={TH}>子公司</TableHead><TableHead className={TH}>运行</TableHead><TableHead className={TH}>失败率</TableHead><TableHead className={TH}>降级</TableHead><TableHead className={TH}>Token</TableHead><TableHead className={TH}>成本</TableHead><TableHead className={TH}>最近运行</TableHead><TableHead className={TH}>AI 开关（已开启）</TableHead></TableRow>
                </TableHeader>
                <TableBody>
                  {d.tenants.map((t) => {
                    const u = d.usage.find((x) => x.tenant_id === t.tenant_id);
                    const on = d.flags.filter((f) => f.tenant_id === t.tenant_id && f.enabled);
                    return (
                      <TableRow key={t.tenant_id} className="border-t hover:bg-secondary">
                        <TableCell className={`${TD} font-medium`}>{t.name}</TableCell>
                        <TableCell className={TD}>{u?.runs ?? 0}</TableCell>
                        <TableCell className={TD}>{u && u.runs ? `${((u.failed / u.runs) * 100).toFixed(1)}%` : "-"}</TableCell>
                        <TableCell className={TD}>{u?.degraded ?? 0}</TableCell>
                        <TableCell className={`${TD} text-muted-foreground`}>{u ? `${u.tokens_in} / ${u.tokens_out}` : "-"}</TableCell>
                        <TableCell className={TD}>{u ? Number(u.cost).toFixed(2) : "-"}</TableCell>
                        <TableCell className={`${TD} text-muted-foreground`}>{u?.last_run_at ? fmtTime(u.last_run_at) : "-"}</TableCell>
                        <TableCell className={TD}>
                          <div className="flex flex-wrap gap-1">
                            {on.length ? on.map((f) => <Badge key={f.flag_key} tone={WARN_ON.has(f.flag_key) ? "red" : "green"}>{FLAG_LABELS[f.flag_key] ?? f.flag_key}</Badge>)
                              : <span className="text-xs text-gray-400">均未开启</span>}
                          </div>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </div>
            <div className="text-xs text-gray-400">开关含：{d.flag_keys.map((k) => FLAG_LABELS[k] ?? k).join("、")}。开关本身由各子公司管理员在「设置」里管理，集团侧只读。</div>
          </>
        )}
      </div>
    </GroupGate>
  );
}
