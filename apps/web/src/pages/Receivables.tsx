/** P16 回款台账（I5）：全部回款记录 + 审批状态 + 登记入口；核销与逾期标红随 I7 规则完整版。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";

interface Receivable {
  id: string; contract_id: string; plan_id: string | null; money: number;
  return_time: string | null; check_status: number; time: string;
}
interface Contract { id: string; name: string; money: number; received_money: number }

const CK: Record<number, [string, string]> = {
  0: ["未提交", "bg-secondary text-muted-foreground"], 1: ["审批中", "bg-amber-100 text-amber-700"],
  2: ["已核销", "bg-green-100 text-green-700"], 3: ["已拒绝", "bg-red-100 text-red-700"],
  4: ["已撤回", "bg-secondary text-gray-400"],
};

export default function Receivables() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const [form, setForm] = useState({ contract_id: "", money: "" });

  const rows = useQuery({ queryKey: ["receivables-all"], queryFn: () => api.get<Receivable[]>("/receivables") });
  const contracts = useQuery({ queryKey: ["contracts"], queryFn: () => api.get<Contract[]>("/contracts") });

  const create = useMutation({
    // 雪花 ID 以字符串传递（Number() 会丢精度导致 404）
    mutationFn: () => api.post("/receivables", { contract_id: form.contract_id, money: Number(form.money) }),
    onSuccess: () => { setMsg("回款已登记——提交审批通过后核销"); setForm({ contract_id: "", money: "" }); void qc.invalidateQueries({ queryKey: ["receivables-all"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "登记失败"),
  });
  const submit = useMutation({
    mutationFn: (id: string) => api.post(`/receivables/${id}/submit`),
    onSuccess: () => { setMsg("已提交审批"); void qc.invalidateQueries({ queryKey: ["receivables-all"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "提交失败"),
  });

  const name = (cid: string) => contracts.data?.data?.find((c) => c.id === cid)?.name ?? cid;
  const all = rows.data?.data ?? [];

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">回款台账 <span className="text-xs text-gray-400 font-normal">P16 · 回款审批通过后核销合同（received_money 回写）</span></h2>
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}

      <div className="bg-background rounded-lg shadow p-3 flex gap-2 items-end text-sm">
        <NativeSelect className="border rounded px-2 py-1.5" value={form.contract_id}
          onChange={(e) => setForm({ ...form, contract_id: e.target.value })}>
          <option value="">选择合同 *</option>
          {(contracts.data?.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </NativeSelect>
        <Input className="border rounded px-2 py-1.5 w-40" type="number" placeholder="回款金额（元）*"
          value={form.money} onChange={(e) => setForm({ ...form, money: e.target.value })} />
        <Button disabled={!form.contract_id || !form.money || create.isPending}
          onClick={() => create.mutate()}
          className="bg-primary text-white rounded px-3 py-1.5 disabled:opacity-50">登记回款</Button>
        <span className="text-xs text-gray-400 ml-auto">共 {all.length} 笔 · 已核销 {all.filter((r) => r.check_status === 2).reduce((s, r) => s + r.money, 0).toLocaleString()} 元</span>
      </div>

      <div className="bg-background rounded-lg shadow overflow-hidden">
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow>
              <TableHead className="text-left px-4 py-2.5">合同</TableHead><TableHead className="text-left px-4 py-2.5">金额</TableHead>
              <TableHead className="text-left px-4 py-2.5">回款时间</TableHead><TableHead className="text-left px-4 py-2.5">审批状态</TableHead>
              <TableHead className="text-left px-4 py-2.5">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {all.map((r) => {
              const ck = CK[r.check_status] ?? ["?", "bg-secondary"];
              return (
                <TableRow key={r.id} className="border-t hover:bg-secondary">
                  <TableCell className="px-4 py-2.5 font-medium">{name(r.contract_id)}</TableCell>
                  <TableCell className="px-4 py-2.5">{r.money.toLocaleString()} 元</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{r.return_time ? fmtTime(r.return_time) : "-"}</TableCell>
                  <TableCell className="px-4 py-2.5"><span className={`text-xs rounded px-1.5 py-0.5 ${ck[1]}`}>{ck[0]}</span></TableCell>
                  <TableCell className="px-4 py-2.5">
                    {r.check_status === 0 && (
                      <Button className="text-primary hover:underline text-xs" disabled={submit.isPending}
                        onClick={() => submit.mutate(r.id)}>提交审批</Button>
                    )}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
        {!rows.isLoading && !all.length && (
          <div className="p-8 text-sm text-gray-400 text-center">暂无回款记录（先建合同再登记回款）</div>
        )}
      </div>
    </div>
  );
}
