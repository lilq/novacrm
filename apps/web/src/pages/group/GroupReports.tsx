/** P57 集团视图报表（I7）：管辖范围内各子公司的**只读聚合**——阶段分布、终态、人员业绩、线索/客户数。
 * 默认只出汇总、不下钻；每次访问逐次审计；不读取任何记忆，也不含未审定报价、标书、轨迹、联系方式。 */
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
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
                <Table className="w-full text-sm">
                  <TableHeader className="bg-secondary text-muted-foreground">
                    <TableRow><TableHead className={TH}>子公司</TableHead>{stages.map((s) => <TableHead key={s} className={TH}>{d.stage_labels[s] ?? s}</TableHead>)}<TableHead className={TH}>合计</TableHead><TableHead className={TH}>中标</TableHead><TableHead className={TH}>中标金额</TableHead></TableRow>
                  </TableHeader>
                  <TableBody>
                    {d.tenants.map((t) => {
                      const f = d.funnel.filter((x) => x.tenant_id === t.tenant_id);
                      const e = d.ends.filter((x) => x.tenant_id === t.tenant_id && x.end_type === 1);
                      return (
                        <TableRow key={t.tenant_id} className="border-t">
                          <TableCell className={`${TD} font-medium`}>{t.name}</TableCell>
                          {stages.map((s) => {
                            const r = f.find((x) => x.stage_code === s);
                            return <TableCell key={s} className={TD}>{r ? `${r.n} / ${money(r.amount)}` : "-"}</TableCell>;
                          })}
                          <TableCell className={TD}>{f.reduce((a, x) => a + x.n, 0)}</TableCell>
                          <TableCell className={TD}>{e.reduce((a, x) => a + x.n, 0)}</TableCell>
                          <TableCell className={TD}>{money(e.reduce((a, x) => a + x.amount, 0))}</TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </div>
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div className={`${CARD} overflow-hidden`}>
                <div className="px-4 py-3 text-sm font-medium border-b">终态（中标 / 失标）</div>
                <Table className="w-full text-sm">
                  <TableHeader className="bg-secondary text-muted-foreground"><TableRow><TableHead className={TH}>子公司</TableHead><TableHead className={TH}>结果</TableHead><TableHead className={TH}>数量</TableHead><TableHead className={TH}>金额</TableHead></TableRow></TableHeader>
                  <TableBody>
                    {d.ends.map((e, i) => (
                      <TableRow key={i} className="border-t">
                        <TableCell className={TD}>{tenantName(e.tenant_id)}</TableCell>
                        <TableCell className={TD}>{END[e.end_type] ?? e.end_type}</TableCell>
                        <TableCell className={TD}>{e.n}</TableCell>
                        <TableCell className={TD}>{money(e.amount)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
                {!d.ends.length && <Empty text="管辖范围内还没有已结束的项目" />}
              </div>
              <div className={`${CARD} overflow-hidden`}>
                <div className="px-4 py-3 text-sm font-medium border-b">人员业绩（按中标金额）</div>
                <Table className="w-full text-sm">
                  <TableHeader className="bg-secondary text-muted-foreground"><TableRow><TableHead className={TH}>负责人</TableHead><TableHead className={TH}>子公司</TableHead><TableHead className={TH}>项目数</TableHead><TableHead className={TH}>中标</TableHead><TableHead className={TH}>中标金额</TableHead></TableRow></TableHeader>
                  <TableBody>
                    {d.performance.slice(0, 20).map((p, i) => (
                      <TableRow key={i} className="border-t">
                        <TableCell className={`${TD} font-medium`}>{p.owner_name}</TableCell>
                        <TableCell className={TD}>{p.tenant_name}</TableCell>
                        <TableCell className={TD}>{p.total}</TableCell>
                        <TableCell className={TD}>{p.won}</TableCell>
                        <TableCell className={TD}>{money(p.won_amount)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
                {!d.performance.length && <Empty text="暂无项目" />}
              </div>
            </div>
            <div className={`${CARD} overflow-hidden`}>
              <div className="px-4 py-3 text-sm font-medium border-b">线索与客户</div>
              <Table className="w-full text-sm">
                <TableHeader className="bg-secondary text-muted-foreground"><TableRow><TableHead className={TH}>子公司</TableHead><TableHead className={TH}>线索数</TableHead><TableHead className={TH}>客户数</TableHead></TableRow></TableHeader>
                <TableBody>
                  {d.tenants.map((t) => (
                    <TableRow key={t.tenant_id} className="border-t">
                      <TableCell className={`${TD} font-medium`}>{t.name}</TableCell>
                      <TableCell className={TD}>{val(d.leads, t.tenant_id, "n") ?? 0}</TableCell>
                      <TableCell className={TD}>{val(d.customers, t.tenant_id, "n") ?? 0}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          </>
        )}
      </div>
    </GroupGate>
  );
}
