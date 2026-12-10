/** P15 合同列表/详情（I5 商务基础）：列表 + 新建（仅中标商机〔T9〕）+ 提交审批 + 回款/发票详情。
 * 〔T9〕双维状态：lifecycle（草稿/生效/执行中/完成/终止/作废）× check_status（未提交/审批中/通过/拒绝/撤回）。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";

interface Contract {
  id: string; name: string; contract_num: string | null; opp_id: string; customer_id: string;
  money: number; received_money: number; lifecycle_status: number; check_status: number;
  sign_date: string | null; time: string;
}
interface Receivable {
  id: string; contract_id: string; money: number; return_time: string | null;
  return_type: number | null; check_status: number; time: string;
}
interface Invoice {
  id: string; contract_id: string; money: number; title: string | null;
  tax_number: string | null; status: number; time: string;
}
interface Opportunity { id: string; project_name: string; end_type: number | null; customer_id: string | number | null }

const LC: Record<number, [string, string]> = {
  0: ["草稿", "bg-secondary text-muted-foreground"], 1: ["生效", "bg-green-100 text-green-700"],
  2: ["执行中", "bg-blue-100 text-blue-700"], 3: ["已完成", "bg-emerald-100 text-emerald-700"],
  4: ["终止", "bg-red-100 text-red-700"], 5: ["作废", "bg-secondary text-gray-400"],
};
const CK: Record<number, [string, string]> = {
  0: ["未提交", "bg-secondary text-muted-foreground"], 1: ["审批中", "bg-amber-100 text-amber-700"],
  2: ["已通过", "bg-green-100 text-green-700"], 3: ["已拒绝", "bg-red-100 text-red-700"],
  4: ["已撤回", "bg-secondary text-gray-400"],
};

export default function Contracts() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({ opp_id: "", customer_id: "", name: "", money: "", sign_date: "" });
  const [detailId, setDetailId] = useState<string | null>(null);
  const [receiving, setReceiving] = useState<string | null>(null); // 登记回款的合同 ID
  const [recvMoney, setRecvMoney] = useState("");

  const contracts = useQuery({ queryKey: ["contracts"], queryFn: () => api.get<Contract[]>("/contracts") });
  const opps = useQuery({ queryKey: ["opps-for-contract"], queryFn: () => api.get<Opportunity[]>("/opportunities?page_size=100") });
  const receivables = useQuery({
    queryKey: ["receivables", detailId], enabled: detailId != null,
    queryFn: () => api.get<Receivable[]>(`/receivables?contract_id=${detailId}`),
  });
  const invoices = useQuery({
    queryKey: ["invoices"], queryFn: () => api.get<Invoice[]>("/invoices"),
  });

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["contracts"] });
    void qc.invalidateQueries({ queryKey: ["receivables"] });
    void qc.invalidateQueries({ queryKey: ["invoices"] });
  };

  const create = useMutation({
    // 雪花 ID 以字符串传递（pydantic int 可从字符串解析）；Number() 会丢精度（>2^53）导致 404
    mutationFn: () => api.post("/contracts", {
      opp_id: form.opp_id, customer_id: form.customer_id, name: form.name,
      money: form.money ? Number(form.money) : null, sign_date: form.sign_date || null,
    }),
    onSuccess: () => { setMsg("合同已创建（草稿）——可提交审批生效"); setCreating(false); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "创建失败"),
  });
  const submit = useMutation({
    mutationFn: (id: string) => api.post(`/contracts/${id}/submit`, {}),
    onSuccess: () => { setMsg("已提交审批（审批中字段锁定）——可在审批中心跟踪"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "提交失败"),
  });
  const addReceivable = useMutation({
    mutationFn: ({ contractId, money }: { contractId: string; money: number }) =>
      api.post("/receivables", { contract_id: contractId, money }), // 同上：ID 保持字符串
    onSuccess: () => { setMsg("回款已登记——提交审批通过后核销合同"); setReceiving(null); setRecvMoney(""); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "登记失败"),
  });

  const wonOpps = (opps.data?.data ?? []).filter((o) => o.end_type === 1 || o.end_type === 3);
  const rows = contracts.data?.data ?? [];

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h2 className="text-lg font-semibold">合同 <span className="text-xs text-gray-400 font-normal">P15 · 生效须过审批（〔T9〕双维状态）</span></h2>
        <Button onClick={() => setCreating(true)} className="bg-primary text-white rounded px-3 py-1.5 text-sm">+ 新建合同</Button>
      </div>
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}

      <div className="bg-background rounded-lg shadow overflow-hidden">
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow>
              <TableHead className="text-left px-4 py-2.5">名称</TableHead><TableHead className="text-left px-4 py-2.5">编号</TableHead>
              <TableHead className="text-left px-4 py-2.5">金额</TableHead><TableHead className="text-left px-4 py-2.5">已回款</TableHead>
              <TableHead className="text-left px-4 py-2.5">生命周期</TableHead><TableHead className="text-left px-4 py-2.5">审批状态</TableHead>
              <TableHead className="text-left px-4 py-2.5">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((c) => {
              const lc = LC[c.lifecycle_status] ?? ["?", "bg-secondary"];
              const ck = CK[c.check_status] ?? ["?", "bg-secondary"];
              return (
                <TableRow key={c.id} className="border-t hover:bg-secondary">
                  <TableCell className="px-4 py-2.5 font-medium">
                    <Button className="text-primary hover:underline" onClick={() => setDetailId(detailId === c.id ? null : c.id)}>
                      {c.name}
                    </Button>
                    {c.sign_date && <div className="text-xs text-gray-400">签约 {fmtTime(c.sign_date)}</div>}
                  </TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{c.contract_num ?? "-"}</TableCell>
                  <TableCell className="px-4 py-2.5">{c.money.toLocaleString()} 元</TableCell>
                  <TableCell className="px-4 py-2.5 text-green-700">{c.received_money.toLocaleString()} 元</TableCell>
                  <TableCell className="px-4 py-2.5"><span className={`text-xs rounded px-1.5 py-0.5 ${lc[1]}`}>{lc[0]}</span></TableCell>
                  <TableCell className="px-4 py-2.5"><span className={`text-xs rounded px-1.5 py-0.5 ${ck[1]}`}>{ck[0]}</span></TableCell>
                  <TableCell className="px-4 py-2.5 space-x-2">
                    {c.check_status === 0 && c.lifecycle_status === 0 && (
                      <Button className="text-primary hover:underline text-xs" disabled={submit.isPending}
                        onClick={() => submit.mutate(c.id)}>提交审批</Button>
                    )}
                    <Button className="text-muted-foreground hover:underline text-xs"
                      onClick={() => { setReceiving(receiving === c.id ? null : c.id); setRecvMoney(""); }}>登记回款</Button>
                    {receiving === c.id && (
                      <span className="inline-flex items-center gap-1">
                        <Input autoFocus type="number" min="0" placeholder="回款金额（元）"
                          className="border rounded px-2 py-1 text-xs w-32" value={recvMoney}
                          onChange={(e) => setRecvMoney(e.target.value)} />
                        <Button className="text-primary hover:underline text-xs" disabled={!(Number(recvMoney) > 0) || addReceivable.isPending}
                          onClick={() => addReceivable.mutate({ contractId: c.id, money: Number(recvMoney) })}>确认</Button>
                      </span>
                    )}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
        {!contracts.isLoading && !rows.length && (
          <div className="p-8 text-sm text-gray-400 text-center">暂无合同（仅中标/合同签订商机可建〔T9〕）</div>
        )}
        {detailId && (
          <div className="border-t bg-secondary px-4 py-3 text-xs space-y-2">
            <div className="font-medium text-muted-foreground">合同详情 · 回款与发票</div>
            <div className="grid grid-cols-2 gap-2">
              <div className="bg-background rounded border px-3 py-2">
                <div className="text-gray-400 mb-1">回款记录</div>
                {(receivables.data?.data ?? []).filter((r) => r.contract_id === detailId).map((r) => (
                  <div key={r.id}>{r.money.toLocaleString()} 元 · {r.check_status === 2 ? "已核销" : r.check_status === 1 ? "审批中" : "未提交"}
                    {r.return_time && ` · ${fmtTime(r.return_time)}`}</div>
                ))}
                {!(receivables.data?.data ?? []).filter((r) => r.contract_id === detailId).length && <div className="text-muted-foreground">无</div>}
              </div>
              <div className="bg-background rounded border px-3 py-2">
                <div className="text-gray-400 mb-1">发票</div>
                {(invoices.data?.data ?? []).filter((i) => i.contract_id === detailId).map((i) => (
                  <div key={i.id}>{i.money.toLocaleString()} 元 · {i.status === 1 ? "已开" : i.status === 2 ? "作废" : "待开"}
                    {i.title && ` · ${i.title}`}</div>
                ))}
                {!(invoices.data?.data ?? []).filter((i) => i.contract_id === detailId).length && <div className="text-muted-foreground">无</div>}
              </div>
            </div>
          </div>
        )}
      </div>

      {creating && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setCreating(false)}>
          <div className="bg-background rounded-lg p-6 w-[520px] space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="font-medium text-sm">新建合同（仅中标商机〔T9〕）</h3>
            <NativeSelect className="w-full border rounded px-3 py-2 text-sm" value={form.opp_id}
              onChange={(e) => {
                const opp = wonOpps.find((o) => o.id === e.target.value);
                // 选中商机即自动带出其客户（customer_id 随商机返回），无需手填雪花 ID
                setForm({ ...form, opp_id: e.target.value,
                  customer_id: opp?.customer_id != null ? String(opp.customer_id) : form.customer_id,
                  name: opp ? `${opp.project_name}合同` : form.name });
              }}>
              <option value="">选择中标商机 *</option>
              {wonOpps.map((o) => <option key={o.id} value={o.id}>{o.project_name}</option>)}
            </NativeSelect>
            <Input className="w-full border rounded px-3 py-2 text-sm" placeholder="客户 ID *（选择商机自动带出）" value={form.customer_id}
              onChange={(e) => setForm({ ...form, customer_id: e.target.value })} />
            <Input className="w-full border rounded px-3 py-2 text-sm" placeholder="合同名称 *" value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })} />
            <Input className="w-full border rounded px-3 py-2 text-sm" placeholder="合同金额（元）" type="number" value={form.money}
              onChange={(e) => setForm({ ...form, money: e.target.value })} />
            <Input className="w-full border rounded px-3 py-2 text-sm" type="date" value={form.sign_date}
              onChange={(e) => setForm({ ...form, sign_date: e.target.value })} />
            <div className="flex justify-end gap-2">
              <Button className="px-4 py-1.5 text-sm border rounded" onClick={() => setCreating(false)}>取消</Button>
              <Button disabled={!form.opp_id || !form.customer_id || form.name.length < 2 || create.isPending}
                onClick={() => create.mutate()}
                className="px-4 py-1.5 text-sm bg-primary text-white rounded disabled:opacity-50">创建</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
