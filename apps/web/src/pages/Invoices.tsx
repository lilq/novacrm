/** P17 发票列表（I5 商务基础）：发票申请登记与状态；审批联动随商务迭代完整版。 */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";

interface Invoice {
  id: string; contract_id: string; invoice_apply_number: string | null; money: number;
  title: string | null; tax_number: string | null; status: number; time: string;
}
interface Contract { id: string; name: string }
const ST: Record<number, [string, string]> = {
  0: ["待开", "bg-amber-100 text-amber-700"], 1: ["已开", "bg-green-100 text-green-700"],
  2: ["作废", "bg-gray-100 text-gray-400"],
};

export default function Invoices() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const [form, setForm] = useState({ contract_id: "", money: "", title: "", tax_number: "" });

  const rows = useQuery({ queryKey: ["invoices"], queryFn: () => api.get<Invoice[]>("/invoices") });
  const contracts = useQuery({ queryKey: ["contracts"], queryFn: () => api.get<Contract[]>("/contracts") });
  const create = useMutation({
    // 雪花 ID 以字符串传递（Number() 会丢精度导致 404）
    mutationFn: () => api.post("/invoices", {
      contract_id: form.contract_id, money: Number(form.money),
      title: form.title || null, tax_number: form.tax_number || null,
    }),
    onSuccess: () => { setMsg("发票申请已登记"); setForm({ contract_id: "", money: "", title: "", tax_number: "" }); void qc.invalidateQueries({ queryKey: ["invoices"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "登记失败"),
  });

  const name = (cid: string) => contracts.data?.data?.find((c) => c.id === cid)?.name ?? cid;
  const all = rows.data?.data ?? [];

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">发票 <span className="text-xs text-gray-400 font-normal">P17 · 发票申请与状态</span></h2>
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}
      <div className="bg-white rounded-lg shadow p-3 flex flex-wrap gap-2 items-end text-sm">
        <select className="border rounded px-2 py-1.5" value={form.contract_id}
          onChange={(e) => setForm({ ...form, contract_id: e.target.value })}>
          <option value="">选择合同 *</option>
          {(contracts.data?.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        <input className="border rounded px-2 py-1.5 w-36" type="number" placeholder="金额（元）*"
          value={form.money} onChange={(e) => setForm({ ...form, money: e.target.value })} />
        <input className="border rounded px-2 py-1.5 w-48" placeholder="发票抬头" value={form.title}
          onChange={(e) => setForm({ ...form, title: e.target.value })} />
        <input className="border rounded px-2 py-1.5 w-44" placeholder="税号" value={form.tax_number}
          onChange={(e) => setForm({ ...form, tax_number: e.target.value })} />
        <button disabled={!form.contract_id || !form.money || create.isPending} onClick={() => create.mutate()}
          className="bg-blue-600 text-white rounded px-3 py-1.5 disabled:opacity-50">登记发票</button>
      </div>
      <div className="bg-white rounded-lg shadow overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr>
              <th className="text-left px-4 py-2.5">合同</th><th className="text-left px-4 py-2.5">申请编号</th>
              <th className="text-left px-4 py-2.5">金额</th><th className="text-left px-4 py-2.5">抬头</th>
              <th className="text-left px-4 py-2.5">状态</th><th className="text-left px-4 py-2.5">登记时间</th>
            </tr>
          </thead>
          <tbody>
            {all.map((i) => {
              const st = ST[i.status] ?? ["?", "bg-gray-100"];
              return (
                <tr key={i.id} className="border-t hover:bg-gray-50">
                  <td className="px-4 py-2.5 font-medium">{name(i.contract_id)}</td>
                  <td className="px-4 py-2.5 text-gray-500">{i.invoice_apply_number ?? "-"}</td>
                  <td className="px-4 py-2.5">{i.money.toLocaleString()} 元</td>
                  <td className="px-4 py-2.5 text-gray-500">{i.title ?? "-"}{i.tax_number && <span className="text-xs text-gray-300"> · {i.tax_number}</span>}</td>
                  <td className="px-4 py-2.5"><span className={`text-xs rounded px-1.5 py-0.5 ${st[1]}`}>{st[0]}</span></td>
                  <td className="px-4 py-2.5 text-gray-500">{fmtTime(i.time)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!rows.isLoading && !all.length && <div className="p-8 text-sm text-gray-400 text-center">暂无发票记录</div>}
      </div>
    </div>
  );
}
