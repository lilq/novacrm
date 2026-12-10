/** P24 达成看板（I7）：按周期看各维度的目标、实际与达成情况（只读；制定与提交在 P23 目标树）。
 *  数据按你的数据权限过滤；实际值来自业务表聚合，不是手填。 */
import { Table, TableHeader, TableBody, TableRow, TableHead } from "@/components/ui/table";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { CARD, PageHead, PeriodPicker, TH, money } from "./i7ui";
import { DIMENSIONS, RateBar, StatusBadge, TableCell, flattenTree, type TargetNode } from "./targetsShared";

const fmtVal = (dim: number, v: string | null | undefined) =>
  v === null || v === undefined ? "-" : dim === 3 ? v : `${money(v)} 元`;

export default function TargetBoard() {
  const [period, setPeriod] = useState(String(new Date().getFullYear()));
  const tree = useQuery({ queryKey: ["targets-tree", period], queryFn: () => api.get<TargetNode[]>(`/targets/tree?period=${period}`) });
  const rows = flattenTree(tree.data?.data ?? []);
  const roots = rows.filter((r) => r.depth === 0 && r.status === 2);

  // 各维度只汇总已生效的根目标，避免把草稿与下级重复计入
  const byDim = [1, 2, 3].map((d) => {
    const rs = roots.filter((r) => r.dimension === d);
    const amount = rs.reduce((s, r) => s + Number(r.amount), 0);
    const actual = rs.reduce((s, r) => s + Number(r.actual ?? 0), 0);
    return { d, count: rs.length, amount, actual, rate: amount ? (actual / amount) * 100 : null };
  });

  return (
    <div className="space-y-4">
      <PageHead page="P24" title="达成看板" desc="只统计已生效的根目标（下级与集团下发的不重复计入）。"
        right={<><PeriodPicker value={period} onChange={setPeriod} /><Link to="/targets" className="text-sm text-primary underline">去目标树</Link></>} />
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {byDim.map((k) => (
          <div key={k.d} className={`${CARD} p-4`}>
            <div className="text-xs text-muted-foreground">{DIMENSIONS[k.d]}</div>
            <div className="text-2xl font-semibold mt-1">{k.count ? fmtVal(k.d, String(k.actual)) : "-"}</div>
            <div className="text-xs text-muted-foreground mt-1">目标 {k.count ? fmtVal(k.d, String(k.amount)) : "-"} · {k.count} 项</div>
            <div className="mt-2"><RateBar rate={k.rate === null ? null : Math.round(k.rate * 10) / 10} /></div>
          </div>
        ))}
      </div>
      <div className={`${CARD} overflow-hidden`}>
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow><TableHead className={TH}>目标</TableHead><TableHead className={TH}>维度</TableHead><TableHead className={TH}>目标值</TableHead><TableHead className={TH}>实际</TableHead><TableHead className={TH}>达成率</TableHead><TableHead className={TH}>差额</TableHead><TableHead className={TH}>状态</TableHead></TableRow>
          </TableHeader>
          <TableBody>
            {rows.filter((r) => r.depth === 0).map((r) => (
              <TableRow key={r.id} className="border-t hover:bg-secondary">
                <TableCell><span className="font-medium">{r.owner_name}</span><span className="text-xs text-gray-400 ml-1">{r.owner_type_label}</span></TableCell>
                <TableCell muted>{r.dimension_label}</TableCell>
                <TableCell>{fmtVal(r.dimension, r.amount)}</TableCell>
                <TableCell>{fmtVal(r.dimension, r.actual)}</TableCell>
                <TableCell><RateBar rate={r.achievement_rate} /></TableCell>
                <TableCell muted>{fmtVal(r.dimension, r.gap)}</TableCell>
                <TableCell><StatusBadge status={r.status} label={r.status_label} /></TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {tree.isSuccess && !rows.length && <div className="p-8 text-sm text-gray-400 text-center">{period} 暂无目标，先在目标树制定</div>}
      </div>
    </div>
  );
}
