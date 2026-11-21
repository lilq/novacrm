/** P04 线索详情：卡片 + 立项 + 跟进。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useParams, Link } from "react-router-dom";
import { api } from "@/api/client";

interface Lead {
  id: number; lead_unique_code: string; project_name: string; source_type: number; status: number;
  intent_amount: number | null; contact_name: string | null; contact_mobile_mask: string | null;
  tender_code: string | null; estimate_bid_date: string | null; stale: boolean;
  project_id: number | null; customer_id: number | null; last_time: string | null; last_content: string | null;
}
interface Activity { id: number; category: string | null; content: string | null; time: string }

export default function LeadDetail() {
  const { id } = useParams();
  const qc = useQueryClient();
  const [follow, setFollow] = useState("");
  const [estName, setEstName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const lead = useQuery({ queryKey: ["lead", id], queryFn: () => api.get<Lead>(`/leads/${id}`) });
  const acts = useQuery({ queryKey: ["lead-acts", id], queryFn: () => api.get<Activity[]>(`/activities?activity_type=1&activity_type_id=${id}`) });

  const establish = useMutation({
    mutationFn: () => api.post<{ customer: { id: number }; opportunity: { id: number } }>(`/leads/${id}/establish`, { customer_name: estName || undefined }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["lead", id] }),
    onError: (e) => setError(e.message),
  });
  const addFollow = useMutation({
    mutationFn: () => api.post("/activities", { activity_type: 1, activity_type_id: Number(id), content: follow }),
    onSuccess: () => { setFollow(""); qc.invalidateQueries({ queryKey: ["lead-acts", id] }); qc.invalidateQueries({ queryKey: ["lead", id] }); },
  });
  const setStatus = useMutation({
    mutationFn: (status: number) => api.post(`/leads/${id}/status`, { status }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["lead", id] }),
  });

  if (lead.isLoading) return <div className="text-sm text-gray-400">加载中…</div>;
  const l = lead.data?.data;
  if (!l) return <div className="text-sm text-gray-400">线索不存在</div>;

  return (
    <div className="space-y-4 max-w-4xl">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">
          {l.stale && <span className="text-red-500 mr-1" title="逾期标红">●</span>}
          {l.project_name}
          <span className="text-sm text-gray-400 ml-3">{l.lead_unique_code}</span>
        </h2>
        <Link to="/leads" className="text-sm text-gray-500 hover:text-blue-600">← 返回列表</Link>
      </div>

      <div className="bg-white rounded-lg shadow p-5 grid grid-cols-3 gap-y-3 text-sm">
        <Field label="状态" value={["待处理", "跟进中", "培育中", "已立项", "无效"][l.status]} />
        <Field label="来源" value={["公告采集", "招标平台", "官网", "广告", "转介绍", "导入", "手工"][l.source_type - 1] ?? l.source_type} />
        <Field label="意向金额" value={l.intent_amount != null ? `¥${Number(l.intent_amount).toLocaleString()}` : "-"} />
        <Field label="联系人" value={`${l.contact_name ?? "-"} ${l.contact_mobile_mask ?? ""}`} />
        <Field label="招标编号" value={l.tender_code ?? "-"} />
        <Field label="预计投标" value={l.estimate_bid_date?.slice(0, 10) ?? "-"} />
        {l.status === 3 && (
          <>
            <Field label="客户（已立项）" value={<Link className="text-blue-600" to={`/customers/${l.customer_id}`}>查看客户 360 →</Link>} />
            <Field label="商机（已立项）" value={<Link className="text-blue-600" to={`/opportunities/${l.project_id}`}>查看商机 →</Link>} />
          </>
        )}
      </div>

      {l.status !== 3 && l.status !== 4 && (
        <div className="bg-white rounded-lg shadow p-5 space-y-3">
          <div className="text-sm font-medium">立项（一个事务生成 客户 + 联系人 + 商机，并回填链路）</div>
          {error && <div className="text-sm text-red-600">{error}</div>}
          <div className="flex gap-2">
            <input className="flex-1 border rounded px-3 py-2 text-sm" placeholder="客户名称（默认 = 项目名）" value={estName} onChange={(e) => setEstName(e.target.value)} />
            <button disabled={establish.isPending} onClick={() => establish.mutate()} className="bg-blue-600 text-white rounded px-4 py-2 text-sm disabled:opacity-50">
              {establish.isPending ? "立项中…" : "确认立项"}
            </button>
          </div>
          <div className="flex gap-2 text-sm">
            <button onClick={() => setStatus.mutate(2)} className="border rounded px-3 py-1.5">转为培育中</button>
            <button onClick={() => setStatus.mutate(4)} className="border rounded px-3 py-1.5 text-red-600">标记无效</button>
          </div>
        </div>
      )}

      <div className="bg-white rounded-lg shadow p-5 space-y-3">
        <div className="text-sm font-medium">跟进记录</div>
        <div className="flex gap-2">
          <input className="flex-1 border rounded px-3 py-2 text-sm" placeholder="记录跟进内容…" value={follow} onChange={(e) => setFollow(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && follow && addFollow.mutate()} />
          <button disabled={!follow || addFollow.isPending} onClick={() => addFollow.mutate()} className="bg-blue-600 text-white rounded px-4 py-2 text-sm disabled:opacity-50">提交</button>
        </div>
        <div>
          {(acts.data?.data ?? []).map((a) => (
            <div key={a.id} className="py-2 border-b last:border-0 text-sm">
              <div className="text-gray-700">{a.content}</div>
              <div className="text-xs text-gray-400">{a.time?.slice(0, 16).replace("T", " ")}</div>
            </div>
          ))}
          {!acts.data?.data?.length && <div className="text-sm text-gray-400 py-2">暂无跟进记录</div>}
        </div>
      </div>
    </div>
  );
}

function Field({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <div className="text-xs text-gray-400">{label}</div>
      <div>{value}</div>
    </div>
  );
}
