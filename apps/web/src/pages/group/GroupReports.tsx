/** P57 集团视图报表（I7）：管辖范围内各子公司的**只读聚合**——阶段分布、终态、人员业绩、线索/客户数。
 * 默认只出汇总、不下钻；每次访问逐次审计；不读取任何记忆，也不含未审定报价、标书、轨迹、联系方式。 */
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { isGroupManager, useMe } from "../../hooks/useMe";
import { CARD, Empty, PageHead, TD, TH, money } from "../i7ui";
import { GroupGate } from "./GroupGate";

interface Overview {
  tenants: { tenant_id: string; name: string }[];
  funnel: { tenant_id: string; tenant_name: string; stage_code: string; n: number; amount: number }[];
  ends: { tenant_id: string; end_type: number; n: number; amount: number }[];
  performance: { tenant_id: string; tenant_name: string; owner_name: string; total: number; won: number; won_amount: number }[];
  leads: { tenant_id: string; n: number }[];
  customers: { tenant_id: string; n: number }[];
  stage_labels: Record<string, string>;
  empty_reason?: string;
}

const END: Record<number, string> = { 1: "中标", 2: "失标" };

export default function GroupReports() {
  const me = useMe();
  const ov = useQuery({ queryKey: ["group-overview"], queryFn: () => api.get<Overview>("/group/overview"), enabled: !!me.data && isGroupManager(me.data) });
  const d = ov.data?.data;
  const stages = Object.keys(d?.stage_labels ?? {});
  const tenantName = (id: string) => d?.tenants.find((t) => t.tenant_id === id)?.name ?? id;
  const val = (rows: { tenant_id: string; n?: number }[], tid: string, k: "n") => rows.find((r) => r.tenant_id === tid)?.[k];

  return (
    <GroupGate roles={["manager"]}>
      <div className="space-y-4">
        <PageHead page="P57" title="集团视图报表" desc="按子公司聚合，只出汇总。未审定报价、标书草稿、外勤轨迹、联系方式均不在视图内。" />
        {ov.isLoading && <div className="text-sm text-gray-400">加载中…</div>}
        {ov.isError && <Empty text={ov.error instanceof Error ? ov.error.message : "集团视图不可用"} />}
        {d && d.empty_reason && <Empty text={d.empty_reason} />}
        {d && !d.empty_reason && (
          <>
            <div className={`${CARD} overflow-hidden`}>
              <div className="px-4 py-3 text-sm font-medium border-b">项目阶段分布（项目数 / 估算金额）</div>
              <div className="overflow-auto">
                <table className="w-full text-sm">
                  <thead className="bg-gray-50 text-gray-500">
                    <tr><th className={TH}>子公司</th>{stages.map((s) => <th key={s} className={TH}>{d.stage_labels[s] ?? s}</th>)}<th className={TH}>合计</th><th className={TH}>中标</th><th className={TH}>中标金额</th></tr>
                  </thead>
                  <tbody>
                    {d.tenants.map((t) => {
                      const f = d.funnel.filter((x) => x.tenant_id === t.tenant_id);
                      const e = d.ends.filter((x) => x.tenant_id === t.tenant_id && x.end_type === 1);
                      return (
                        <tr key={t.tenant_id} className="border-t">
                          <td className={`${TD} font-medium`}>{t.name}</td>
                          {stages.map((s) => {
                            const r = f.find((x) => x.stage_code === s);
                            return <td key={s} className={TD}>{r ? `${r.n} / ${money(r.amount)}` : "-"}</td>;
                          })}
                          <td className={TD}>{f.reduce((a, x) => a + x.n, 0)}</td>
                          <td className={TD}>{e.reduce((a, x) => a + x.n, 0)}</td>
                          <td className={TD}>{money(e.reduce((a, x) => a + x.amount, 0))}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div className={`${CARD} overflow-hidden`}>
                <div className="px-4 py-3 text-sm font-medium border-b">终态（中标 / 失标）</div>
                <table className="w-full text-sm">
                  <thead className="bg-gray-50 text-gray-500"><tr><th className={TH}>子公司</th><th className={TH}>结果</th><th className={TH}>数量</th><th className={TH}>金额</th></tr></thead>
                  <tbody>
                    {d.ends.map((e, i) => (
                      <tr key={i} className="border-t">
                        <td className={TD}>{tenantName(e.tenant_id)}</td>
                        <td className={TD}>{END[e.end_type] ?? e.end_type}</td>
                        <td className={TD}>{e.n}</td>
                        <td className={TD}>{money(e.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!d.ends.length && <Empty text="管辖范围内还没有已结束的项目" />}
              </div>
              <div className={`${CARD} overflow-hidden`}>
                <div className="px-4 py-3 text-sm font-medium border-b">人员业绩（按中标金额）</div>
                <table className="w-full text-sm">
                  <thead className="bg-gray-50 text-gray-500"><tr><th className={TH}>负责人</th><th className={TH}>子公司</th><th className={TH}>项目数</th><th className={TH}>中标</th><th className={TH}>中标金额</th></tr></thead>
                  <tbody>
                    {d.performance.slice(0, 20).map((p, i) => (
                      <tr key={i} className="border-t">
                        <td className={`${TD} font-medium`}>{p.owner_name}</td>
                        <td className={TD}>{p.tenant_name}</td>
                        <td className={TD}>{p.total}</td>
                        <td className={TD}>{p.won}</td>
                        <td className={TD}>{money(p.won_amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!d.performance.length && <Empty text="暂无项目" />}
              </div>
            </div>
            <div className={`${CARD} overflow-hidden`}>
              <div className="px-4 py-3 text-sm font-medium border-b">线索与客户</div>
              <table className="w-full text-sm">
                <thead className="bg-gray-50 text-gray-500"><tr><th className={TH}>子公司</th><th className={TH}>线索数</th><th className={TH}>客户数</th></tr></thead>
                <tbody>
                  {d.tenants.map((t) => (
                    <tr key={t.tenant_id} className="border-t">
                      <td className={`${TD} font-medium`}>{t.name}</td>
                      <td className={TD}>{val(d.leads, t.tenant_id, "n") ?? 0}</td>
                      <td className={TD}>{val(d.customers, t.tenant_id, "n") ?? 0}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </GroupGate>
  );
}
