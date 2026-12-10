/** P59 集团目标 / 分解 / 达成（I7，PRD §5.6）：集团制定目标并分解到管辖内的子公司，看跨子公司的达成。
 * 分解时在子公司租户落只读镜像（SECURITY DEFINER 函数），Σ下级 ≥ 上级由服务端校验；实际值经集团安全视图聚合。 */
import { Button, Input, NativeSelect, Table, TableBody, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { isGroupManager, useMe } from "../../hooks/useMe";
import { BTN, BTN_PLAIN, CARD, INPUT, Notice, PageHead, PeriodPicker, TH, WideModal, money, useMsg } from "../i7ui";
import { DIMENSIONS, StatusBadge, TableCell, flattenTree, type TargetNode } from "../targetsShared";
import { GroupGate } from "./GroupGate";

interface Subsidiary { tenant_id: string; name: string }

const fmtVal = (dim: number, v: string | null | undefined) => (v === null || v === undefined ? "-" : dim === 3 ? v : `${money(v)} 元`);

export default function GroupTargets() {
  const qc = useQueryClient();
  const m = useMsg();
  const [period, setPeriod] = useState(String(new Date().getFullYear()));
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ dimension: 1, amount: "", note: "" });
  const [parent, setParent] = useState<TargetNode | null>(null);
  const [items, setItems] = useState<Record<string, string>>({});

  const me = useMe();
  const allowed = !!me.data && isGroupManager(me.data);  // 无数据权限时不发请求（守卫只控制呈现）
  const tree = useQuery({ queryKey: ["group-targets", period], queryFn: () => api.get<TargetNode[]>(`/group/targets?period=${period}`), enabled: allowed });
  const subs = useQuery({ queryKey: ["group-subsidiaries"], queryFn: () => api.get<Subsidiary[]>("/group/subsidiaries"), enabled: allowed });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["group-targets"] });
  const rows = flattenTree(tree.data?.data ?? []);

  const create = useMutation({
    mutationFn: () => api.post("/group/targets", { period, dimension: form.dimension, amount: form.amount, note: form.note || null }),
    onSuccess: () => { m.ok("集团目标已创建（草稿）"); setShowNew(false); refresh(); },
    onError: (e) => m.err(e, "创建失败"),
  });
  const dispatch = useMutation({
    mutationFn: () => api.post<{ dispatched: number; children_sum: string }>(`/group/targets/${parent!.id}/dispatch`, {
      items: Object.entries(items).filter(([, v]) => Number(v) > 0).map(([target_tenant_id, amount]) => ({ target_tenant_id, amount })),
    }),
    onSuccess: (d) => { m.ok(`已分解到 ${d.data.dispatched} 家子公司（下级合计 ${fmtVal(parent!.dimension, d.data.children_sum)}）`); setParent(null); setItems({}); refresh(); },
    onError: (e) => m.err(e, "分解失败"),
  });
  const sum = Object.values(items).reduce((s, v) => s + Number(v || 0), 0);
  const tooSmall = !!parent && Number(parent.amount) > 0 && sum > 0 && sum < Number(parent.amount) - (Number(parent.children_sum) || 0);

  return (
    <GroupGate roles={["manager"]}>
      <div className="space-y-4">
        <PageHead page="P59" title="集团目标" desc="分解时下级合计须 ≥ 上级目标；子公司侧只能看到下发给自己的只读镜像。"
          right={<><PeriodPicker value={period} onChange={setPeriod} /><Button className={BTN} onClick={() => { setForm({ dimension: 1, amount: "", note: "" }); setShowNew(true); }}>制定集团目标</Button></>} />
        <Notice msg={m.msg} />
        <div className={`${CARD} overflow-hidden`}>
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow><TableHead className={TH}>目标</TableHead><TableHead className={TH}>维度</TableHead><TableHead className={TH}>目标值</TableHead><TableHead className={TH}>下级合计</TableHead><TableHead className={TH}>实际</TableHead><TableHead className={TH}>达成率</TableHead><TableHead className={TH}>状态</TableHead><TableHead className={TH}>操作</TableHead></TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((r) => (
                <TableRow key={r.id} className="border-t hover:bg-secondary">
                  <TableCell>
                    <span style={{ display: "inline-block", width: `${r.depth * 20}px` }} />
                    <span className="font-medium">{r.owner_name}</span><span className="text-xs text-gray-400 ml-1">{r.owner_type_label}</span>
                  </TableCell>
                  <TableCell muted>{r.dimension_label}</TableCell>
                  <TableCell>{fmtVal(r.dimension, r.amount)}</TableCell>
                  <TableCell muted>{r.children_count ? fmtVal(r.dimension, r.children_sum) : "-"}</TableCell>
                  <TableCell>{fmtVal(r.dimension, r.actual)}</TableCell>
                  <TableCell>{r.achievement_rate === null ? <span className="text-gray-400">-</span> : (
                    <div className="flex items-center gap-2 min-w-36">
                      <div className="flex-1 h-2 bg-secondary rounded overflow-hidden">
                        <div className={`h-full ${r.achievement_rate >= 100 ? "bg-green-500" : r.achievement_rate >= 60 ? "bg-blue-500" : "bg-amber-500"}`}
                          style={{ width: `${Math.min(100, Math.max(0, r.achievement_rate))}%` }} />
                      </div>
                      <span className="w-16 text-right">{r.achievement_rate.toFixed(1)}%</span>
                    </div>
                  )}</TableCell>
                  <TableCell><StatusBadge status={r.status} label={r.status_label} /></TableCell>
                  <TableCell>
                    {r.owner_type === 1 && r.status === 0 && !r.readonly && (
                      <Button className={BTN_PLAIN} onClick={() => { setParent(r); setItems({}); }}>分解到子公司</Button>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {tree.isSuccess && !rows.length && <div className="p-8 text-sm text-gray-400 text-center">{period} 暂无集团目标</div>}
        </div>
      </div>

      {showNew && (
        <WideModal title={`制定集团目标 · ${period}`} onClose={() => setShowNew(false)}>
          <Notice msg={m.msg} />
          <NativeSelect className={`${INPUT} w-full`} value={form.dimension} onChange={(e) => setForm({ ...form, dimension: Number(e.target.value) })}>
            {[1, 2, 3].map((d) => <option key={d} value={d}>{DIMENSIONS[d]}</option>)}
          </NativeSelect>
          <Input className={`${INPUT} w-full`} type="number" min="0.01" step="0.01" placeholder="目标值" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} />
          <Input className={`${INPUT} w-full`} placeholder="备注（可选）" value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
          <div className="flex justify-end gap-2">
            <Button className={BTN_PLAIN} onClick={() => setShowNew(false)}>取消</Button>
            <Button className={BTN} disabled={Number(form.amount) <= 0 || create.isPending} onClick={() => create.mutate()}>创建草稿</Button>
          </div>
        </WideModal>
      )}

      {parent && (
        <WideModal title={`分解「{parent.dimension_label}」目标 ${fmtVal(parent.dimension, parent.amount)} 到子公司`} onClose={() => setParent(null)}>
          <Notice msg={m.msg} />
          {(subs.data?.data ?? []).map((s) => (
            <label key={s.tenant_id} className="flex items-center justify-between gap-3 text-sm">
              <span>{s.name}</span>
              <Input className={`${INPUT} w-40`} type="number" min="0" step="0.01" placeholder="分配目标值（留空 = 不下发）" value={items[s.tenant_id] ?? ""}
                onChange={(e) => setItems({ ...items, [s.tenant_id]: e.target.value })} />
            </label>
          ))}
          <div className={`text-xs ${tooSmall ? "text-destructive" : "text-muted-foreground"}`}>
            本次分配合计 {fmtVal(parent.dimension, String(sum))}；已有下级合计 {fmtVal(parent.dimension, parent.children_sum)}；要求 Σ下级 ≥ {fmtVal(parent.dimension, parent.amount)}
          </div>
          <div className="flex justify-end gap-2">
            <Button className={BTN_PLAIN} onClick={() => setParent(null)}>取消</Button>
            <Button className={BTN} disabled={sum <= 0 || dispatch.isPending} onClick={() => dispatch.mutate()}>下发</Button>
          </div>
        </WideModal>
      )}
    </GroupGate>
  );
}
