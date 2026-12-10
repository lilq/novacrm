/** P23 目标树（I7，PRD §5.6）：按周期制定/分解目标并提交审核。
 *
 * 硬约束〔R25〕：下级目标合计 ≥ 上级目标（提交时校验，不满足返回 409 并给出差额）；
 * 下级的周期与维度须与上级一致。提交后进入统一审批引擎（P18 / 集团审批 P56）。 */
import { Button, Input, NativeSelect, Table, TableBody, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useMe, isTenantAdmin } from "@/hooks/useMe";
import { BTN, BTN_DANGER, BTN_PLAIN, CARD, INPUT, Notice, PageHead, PeriodPicker, TH, money, useMsg } from "./i7ui";
import { DIMENSIONS, OWNER_TYPES, StatusBadge, TableCell, flattenTree, type TargetNode } from "./targetsShared";

interface Dept { id: string; name: string }
interface Member { membership_id: string; user_id: string; realname: string }

export default function TargetTree() {
  const me = useMe();
  const qc = useQueryClient();
  const m = useMsg();
  const [period, setPeriod] = useState(String(new Date().getFullYear()));
  const [editing, setEditing] = useState<TargetNode | null>(null);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ owner_type: 5, owner_id: "", parent_target_id: "", dimension: 1, amount: "", note: "" });
  const [patch, setPatch] = useState({ amount: "", note: "" });

  const tree = useQuery({ queryKey: ["targets-tree", period], queryFn: () => api.get<TargetNode[]>(`/targets/tree?period=${period}`) });
  const depts = useQuery({ queryKey: ["depts"], queryFn: () => api.get<Dept[]>("/org/depts"), enabled: showNew });
  const members = useQuery({ queryKey: ["org-members"], queryFn: () => api.get<Member[]>("/org/members"), enabled: showNew });
  const canManage = !!me.data && (isTenantAdmin(me.data) || me.data.data_scope !== 1);
  const refresh = () => void qc.invalidateQueries({ queryKey: ["targets-tree"] });

  const create = useMutation({
    mutationFn: () => api.post("/targets", {
      owner_type: form.owner_type, owner_id: form.owner_id, period, dimension: form.dimension,
      amount: form.amount, parent_target_id: form.parent_target_id || null, note: form.note || null,
    }),
    onSuccess: () => { m.ok("目标已创建（草稿）。提交审核前请确认下级合计 ≥ 上级"); setShowNew(false); setForm({ ...form, amount: "", note: "" }); refresh(); },
    onError: (e) => m.err(e, "创建失败"),
  });
  const submit = useMutation({
    mutationFn: (id: string) => api.post(`/targets/${id}/submit`),
    onSuccess: () => { m.ok("已提交目标审核"); refresh(); },
    onError: (e) => m.err(e, "提交失败"),
  });
  const update = useMutation({
    mutationFn: (id: string) => api.patch(`/targets/${id}`, { amount: patch.amount, note: patch.note || null }),
    onSuccess: () => { m.ok("目标已修改"); setEditing(null); refresh(); },
    onError: (e) => m.err(e, "修改失败"),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.del(`/targets/${id}`),
    onSuccess: () => { m.ok("目标已删除"); refresh(); },
    onError: (e) => m.err(e, "删除失败"),
  });

  const rows = flattenTree(tree.data?.data ?? []);
  const myId = me.data?.user_id ?? "";
  const ownerOptions = (t: number) => {
    if (t === 2) return <option value={me.data?.tenant_id}>本子公司</option>;
    if (t === 4) return (depts.data?.data ?? []).map((d) => <option key={d.id} value={d.id}>{d.name}</option>);
    return (
      <>
        <option value={myId}>我本人</option>
        {(members.data?.data ?? []).filter((x) => x.user_id !== myId).map((x) => <option key={x.membership_id} value={x.user_id}>{x.realname || x.user_id}</option>)}
      </>
    );
  };
  const ownerTypeOptions = canManage ? [2, 4, 5] : [5];

  return (
    <div className="space-y-4">
      <PageHead page="P23" title="目标树" desc="下级目标合计须 ≥ 上级目标；下级的周期与维度须与上级一致。提交后进入审批。"
        right={<>
          <PeriodPicker value={period} onChange={setPeriod} />
          <Button className={BTN} onClick={() => { setForm({ owner_type: ownerTypeOptions[0], owner_id: ownerTypeOptions[0] === 2 ? (me.data?.tenant_id ?? "") : myId, parent_target_id: "", dimension: 1, amount: "", note: "" }); setShowNew(true); }}>
            制定目标
          </Button>
        </>} />
      <Notice msg={m.msg} />
      <div className={`${CARD} overflow-hidden`}>
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow>
              <TableHead className={TH}>目标</TableHead><TableHead className={TH}>维度</TableHead><TableHead className={TH}>目标值</TableHead><TableHead className={TH}>下级合计</TableHead>
              <TableHead className={TH}>实际</TableHead><TableHead className={TH}>达成率</TableHead><TableHead className={TH}>差额</TableHead><TableHead className={TH}>状态</TableHead><TableHead className={TH}>操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((r) => (
              <TableRow key={r.id} className="border-t hover:bg-secondary">
                <TableCell>
                  <span style={{ display: "inline-block", width: `${r.depth * 20}px` }} />
                  <span className="font-medium">{r.owner_name}</span>
                  <span className="text-xs text-gray-400 ml-1">{r.owner_type_label}</span>
                  {r.note && <div className="text-xs text-gray-400 ml-1">{r.note}</div>}
                </TableCell>
                <TableCell muted>{r.dimension_label}</TableCell>
                <TableCell>{r.dimension === 3 ? r.amount : `${money(r.amount)} 元`}</TableCell>
                <TableCell muted>{r.children_count ? (r.dimension === 3 ? r.children_sum : `${money(r.children_sum)} 元`) : "-"}</TableCell>
                <TableCell>{r.actual === null ? "-" : r.dimension === 3 ? r.actual : `${money(r.actual)} 元`}</TableCell>
                <TableCell>
                  {r.achievement_rate === null ? <span className="text-gray-400">-</span> : (
                    <div className="flex items-center gap-2 min-w-36">
                      <div className="flex-1 h-2 bg-secondary rounded overflow-hidden">
                        <div className={`h-full ${r.achievement_rate >= 100 ? "bg-green-500" : r.achievement_rate >= 60 ? "bg-blue-500" : "bg-amber-500"}`}
                          style={{ width: `${Math.min(100, Math.max(0, r.achievement_rate))}%` }} />
                      </div>
                      <span className="w-16 text-right">{r.achievement_rate.toFixed(1)}%</span>
                    </div>
                  )}
                </TableCell>
                <TableCell muted>{r.gap === null ? "-" : r.dimension === 3 ? r.gap : `${money(r.gap)} 元`}</TableCell>
                <TableCell><StatusBadge status={r.status} label={r.status_label} /></TableCell>
                <TableCell>
                  {r.readonly ? <span className="text-xs text-gray-400">集团下发 · 只读</span> : (
                    <div className="flex gap-1 flex-wrap">
                      {r.status === 0 && <Button className={BTN_PLAIN} disabled={submit.isPending} onClick={() => submit.mutate(r.id)}>提交审核</Button>}
                      {(r.status === 0 || r.status === 3) && <Button className={BTN_PLAIN} onClick={() => { setEditing(r); setPatch({ amount: r.amount, note: r.note ?? "" }); }}>修改</Button>}
                      {r.status === 0 && r.children_count === 0 && <Button className={BTN_DANGER} disabled={remove.isPending} onClick={() => { if (window.confirm("删除这条草稿目标？")) remove.mutate(r.id); }}>删除</Button>}
                    </div>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {tree.isSuccess && !rows.length && <div className="p-8 text-sm text-gray-400 text-center">{period} 暂无目标</div>}
      </div>

      {showNew && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setShowNew(false)}>
          <div className="bg-background rounded-lg p-6 w-full max-w-lg mx-4 space-y-3 text-sm" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium">制定目标 · {period}</h3>
            <label className="block text-xs text-muted-foreground">归属类型
              <NativeSelect className={`${INPUT} w-full mt-1`} value={form.owner_type} onChange={(e) => {
                const t = Number(e.target.value);
                setForm({ ...form, owner_type: t, owner_id: t === 2 ? (me.data?.tenant_id ?? "") : myId });
              }}>
                {ownerTypeOptions.map((t) => <option key={t} value={t}>{OWNER_TYPES[t]}</option>)}
              </NativeSelect>
            </label>
            {form.owner_type !== 2 && (
              <label className="block text-xs text-muted-foreground">归属对象
                <NativeSelect className={`${INPUT} w-full mt-1`} value={form.owner_id} onChange={(e) => setForm({ ...form, owner_id: e.target.value })}>{ownerOptions(form.owner_type)}</NativeSelect>
              </label>
            )}
            <label className="block text-xs text-muted-foreground">上级目标（可选；周期与维度须一致）
              <NativeSelect className={`${INPUT} w-full mt-1`} value={form.parent_target_id} onChange={(e) => setForm({ ...form, parent_target_id: e.target.value })}>
                <option value="">无（作为根目标）</option>
                {rows.map((r) => <option key={r.id} value={r.id}>{r.owner_name} · {r.dimension_label} · {r.status_label}</option>)}
              </NativeSelect>
            </label>
            <label className="block text-xs text-muted-foreground">维度
              <NativeSelect className={`${INPUT} w-full mt-1`} value={form.dimension} onChange={(e) => setForm({ ...form, dimension: Number(e.target.value) })}>
                {[1, 2, 3].map((d) => <option key={d} value={d}>{DIMENSIONS[d]}</option>)}
              </NativeSelect>
            </label>
            <Input className={`${INPUT} w-full`} type="number" min="0.01" step="0.01" placeholder="目标值（元 / 个）" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} />
            <Input className={`${INPUT} w-full`} placeholder="备注（可选）" value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
            <div className="flex justify-end gap-2">
              <Button className={BTN_PLAIN} onClick={() => setShowNew(false)}>取消</Button>
              <Button className={BTN} disabled={!form.amount || Number(form.amount) <= 0 || create.isPending} onClick={() => create.mutate()}>创建草稿</Button>
            </div>
          </div>
        </div>
      )}

      {editing && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setEditing(null)}>
          <div className="bg-background rounded-lg p-6 w-full max-w-md mx-4 space-y-3 text-sm" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium">修改目标 · {editing.owner_name}</h3>
            <Input className={`${INPUT} w-full`} type="number" min="0.01" step="0.01" value={patch.amount} onChange={(e) => setPatch({ ...patch, amount: e.target.value })} />
            <Input className={`${INPUT} w-full`} placeholder="备注" value={patch.note} onChange={(e) => setPatch({ ...patch, note: e.target.value })} />
            <div className="flex justify-end gap-2">
              <Button className={BTN_PLAIN} onClick={() => setEditing(null)}>取消</Button>
              <Button className={BTN} disabled={Number(patch.amount) <= 0 || update.isPending} onClick={() => update.mutate(editing.id)}>保存</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
