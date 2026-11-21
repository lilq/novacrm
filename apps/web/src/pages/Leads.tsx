/** P03 线索列表（I2 加场景筛选深度）。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";

interface Lead {
  id: number; lead_unique_code: string; project_name: string; source_type: number;
  status: number; contact_name: string | null; contact_mobile_mask: string | null;
  tender_code: string | null; stale: boolean; last_time: string | null;
}

const STATUS = ["待处理", "跟进中", "培育中", "已立项", "无效"];
const SCENES = [
  { key: "", label: "全部" },
  { key: "pending", label: "待处理" },
  { key: "following", label: "跟进中" },
  { key: "nurture", label: "培育中" },
  { key: "stale", label: "逾期标红" },
];

export default function Leads() {
  const [scene, setScene] = useState("");
  const [keyword, setKeyword] = useState("");
  const [showNew, setShowNew] = useState(false);
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: ["leads", scene, keyword],
    queryFn: () => api.get<Lead[]>(`/leads?scene=${scene}&keyword=${encodeURIComponent(keyword)}`),
  });

  const create = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.post("/leads", payload),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["leads"] }); setShowNew(false); },
  });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex gap-2">
          {SCENES.map((s) => (
            <button key={s.key} onClick={() => setScene(s.key)}
              className={`px-3 py-1.5 text-sm rounded ${scene === s.key ? "bg-blue-600 text-white" : "bg-white border hover:bg-gray-50"}`}>
              {s.label}
            </button>
          ))}
        </div>
        <div className="flex gap-2">
          <input className="border rounded px-3 py-1.5 text-sm w-56" placeholder="搜索项目名称" value={keyword} onChange={(e) => setKeyword(e.target.value)} />
          <button onClick={() => setShowNew(true)} className="bg-blue-600 text-white rounded px-4 py-1.5 text-sm">+ 新建线索</button>
        </div>
      </div>

      <div className="bg-white rounded-lg shadow overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr>
              <th className="text-left px-4 py-2.5">编号</th>
              <th className="text-left px-4 py-2.5">项目名称</th>
              <th className="text-left px-4 py-2.5">状态</th>
              <th className="text-left px-4 py-2.5">联系人</th>
              <th className="text-left px-4 py-2.5">招标编号</th>
              <th className="text-left px-4 py-2.5">最后跟进</th>
            </tr>
          </thead>
          <tbody>
            {(data?.data ?? []).map((l) => (
              <tr key={l.id} className="border-t hover:bg-gray-50">
                <td className="px-4 py-2.5 text-gray-500">{l.lead_unique_code}</td>
                <td className="px-4 py-2.5">
                  <Link to={`/leads/${l.id}`} className="hover:text-blue-600">
                    {l.stale && <span className="text-red-500 mr-1" title="逾期标红">●</span>}
                    {l.project_name}
                  </Link>
                </td>
                <td className="px-4 py-2.5">{STATUS[l.status]}</td>
                <td className="px-4 py-2.5">{l.contact_name ?? "-"} {l.contact_mobile_mask ?? ""}</td>
                <td className="px-4 py-2.5 text-gray-500">{l.tender_code ?? "-"}</td>
                <td className="px-4 py-2.5 text-gray-500">{l.last_time?.slice(0, 10) ?? "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {isLoading && <div className="p-4 text-sm text-gray-400">加载中…</div>}
        {!isLoading && !data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">暂无线索</div>}
      </div>

      {showNew && <NewLeadDialog onClose={() => setShowNew(false)} onSubmit={(p) => create.mutate(p)} />}
    </div>
  );
}

function NewLeadDialog({ onClose, onSubmit }: { onClose: () => void; onSubmit: (p: Record<string, unknown>) => void }) {
  const [form, setForm] = useState({ project_name: "", contact_name: "", contact_mobile: "", tender_code: "", intent_amount: "" });
  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-white rounded-lg p-6 w-[480px] space-y-3" onClick={(e) => e.stopPropagation()}>
        <h3 className="font-medium">新建线索</h3>
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder="项目名称 *" value={form.project_name} onChange={(e) => setForm({ ...form, project_name: e.target.value })} />
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder="联系人" value={form.contact_name} onChange={(e) => setForm({ ...form, contact_name: e.target.value })} />
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder="联系手机号（加密存储）" value={form.contact_mobile} onChange={(e) => setForm({ ...form, contact_mobile: e.target.value })} />
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder="招标编号" value={form.tender_code} onChange={(e) => setForm({ ...form, tender_code: e.target.value })} />
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder="意向金额（元）" type="number" value={form.intent_amount} onChange={(e) => setForm({ ...form, intent_amount: e.target.value })} />
        <div className="flex justify-end gap-2 pt-2">
          <button onClick={onClose} className="px-4 py-1.5 text-sm border rounded">取消</button>
          <button disabled={!form.project_name} onClick={() => onSubmit({ ...form, intent_amount: form.intent_amount ? Number(form.intent_amount) : null })}
            className="px-4 py-1.5 text-sm bg-blue-600 text-white rounded disabled:opacity-50">创建</button>
        </div>
      </div>
    </div>
  );
}
