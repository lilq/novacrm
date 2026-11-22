/** 投标中心（I6；P26 申请双视角 / P27 项目详情 / P28 分册 / P29 版本对比 / P30 报价审定 / P33 招标列表）。
 * 状态机〔T22〕：0待受理→1制作中→2审定中→3已同步→4已递交；20拒绝/21撤回。
 * 报价审定 global_forbidden〔R16〕：仅投标部负责人人工操作，本页无任何 AI 写入路径。 */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";

interface Assignee { user_id: string; name?: string | null; lead?: boolean }
interface Req {
  id: string; opp_id: string | null; tender_name: string; tender_code: string | null;
  requester_name?: string | null; head_name?: string | null; assignees: Assignee[];
  required_time: string | null; status: number; reject_reason: string | null;
  tender_extract?: Record<string, unknown> | null; parse_low_confidence?: boolean; time: string;
}
interface SectionVer { id: string; version: number; status: number; content: string; citations: { field: string; evidence: string }[] | null; creator_name?: string | null; time: string }
interface QuoteRow { id: string; amount: number; version: number; status: number; reviewer_name?: string | null; reviewed_at?: string | null; note?: string | null }

const ST: Record<number, [string, string]> = {
  0: ["待受理", "bg-gray-100 text-gray-600"], 1: ["制作中", "bg-blue-100 text-blue-700"],
  2: ["审定中", "bg-amber-100 text-amber-700"], 3: ["已同步", "bg-green-100 text-green-700"],
  4: ["已递交", "bg-emerald-100 text-emerald-700"], 20: ["已拒绝", "bg-red-100 text-red-700"],
  21: ["已撤回", "bg-gray-100 text-gray-400"],
};
const SECTION_NAMES: Record<number, string> = { 1: "商务标", 2: "资信标", 3: "技术标" };

export default function Bid() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const [view, setView] = useState<"all" | "mine">("all");
  const [detailId, setDetailId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [tab, setTab] = useState<"sections" | "quotes" | "parse">("sections");
  const [form, setForm] = useState({ opp_id: "", tender_name: "", tender_code: "" });
  const [secDraft, setSecDraft] = useState({ type: 3, content: "" });
  const [quoteDraft, setQuoteDraft] = useState("");
  const [compare, setCompare] = useState<number[]>([]); // P29 选中的两个版本

  const reqs = useQuery({ queryKey: ["bid-reqs", view], queryFn: () => api.get<Req[]>(`/bid/requests?view=${view}`) });
  const detail = useQuery({ queryKey: ["bid-req", detailId], enabled: detailId != null, queryFn: () => api.get<Req & { sections: Record<string, SectionVer[]>; quotes: QuoteRow[]; can_head: boolean }>(`/bid/requests/${detailId}`) });
  const techVers = useQuery({ queryKey: ["bid-sec-vers", detailId], enabled: detailId != null, queryFn: () => api.get<SectionVer[]>(`/bid/requests/${detailId}/sections/3`) });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["bid-reqs"] });
    void qc.invalidateQueries({ queryKey: ["bid-req"] });
    void qc.invalidateQueries({ queryKey: ["bid-sec-vers"] });
    void qc.invalidateQueries({ queryKey: ["opps"] });
  };
  const act = useMutation({
    mutationFn: ({ path, body, method }: { path: string; body?: unknown; method?: "POST" }) =>
      method === "POST" ? api.post(`/bid/${path}`, body ?? {}) : api.post(`/bid/${path}`, body ?? {}),
    onSuccess: (_r, v) => { setMsg(null); refresh(); void v; },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "操作失败"),
  });

  const d = detail.data?.data;  // api.get 返回响应包装 {data: T}
  const opps = useQuery({ queryKey: ["opps-for-bid"], queryFn: () => api.get<{ id: string; project_name: string }[]>("/opportunities?page_size=100") });

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h2 className="text-lg font-semibold">投标中心 <span className="text-xs text-gray-400 font-normal">P26 申请 / P27 项目 / P28 分册 / P29 对比 / P30 报价审定 / P33 招标视图</span></h2>
        <button onClick={() => setCreating(!creating)} className="bg-blue-600 text-white rounded px-3 py-1.5 text-sm">+ 发起投标申请</button>
      </div>
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}

      {creating && (
        <div className="bg-white rounded-lg shadow p-3 flex gap-2 items-end text-sm">
          <select className="border rounded px-2 py-1.5" value={form.opp_id} onChange={(e) => setForm({ ...form, opp_id: e.target.value })}>
            <option value="">选择商机 *</option>
            {(opps.data?.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.project_name}</option>)}
          </select>
          <input className="border rounded px-2 py-1.5 w-56" placeholder="招标/项目名称 *" value={form.tender_name} onChange={(e) => setForm({ ...form, tender_name: e.target.value })} />
          <input className="border rounded px-2 py-1.5 w-40" placeholder="招标编号" value={form.tender_code} onChange={(e) => setForm({ ...form, tender_code: e.target.value })} />
          <button disabled={!form.opp_id || form.tender_name.length < 2}
            onClick={() => act.mutate({ path: "requests", body: { ...form, opp_id: Number(form.opp_id) }, method: "POST" })}
            className="bg-blue-600 text-white rounded px-3 py-1.5 disabled:opacity-50">提交申请</button>
        </div>
      )}

      <div className="flex gap-2 text-sm">
        {(["all", "mine"] as const).map((v) => (
          <button key={v} onClick={() => setView(v)}
            className={`px-3 py-1.5 rounded ${view === v ? "bg-blue-600 text-white" : "bg-white border hover:bg-gray-50"}`}>
            {v === "all" ? "投标部视角（全部）" : "我的申请"}
          </button>
        ))}
      </div>

      <div className="bg-white rounded-lg shadow overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr><th className="text-left px-4 py-2.5">招标名称</th><th className="text-left px-4 py-2.5">发起人</th>
              <th className="text-left px-4 py-2.5">负责人</th><th className="text-left px-4 py-2.5">状态</th>
              <th className="text-left px-4 py-2.5">解析</th><th className="text-left px-4 py-2.5">时间</th></tr>
          </thead>
          <tbody>
            {(reqs.data?.data ?? []).map((r) => {
              const st = ST[r.status] ?? ["?", "bg-gray-100"];
              return (
                <tr key={r.id} className={`border-t hover:bg-gray-50 cursor-pointer ${detailId === r.id ? "bg-blue-50" : ""}`}
                  onClick={() => { setDetailId(r.id); setCompare([]); }}>
                  <td className="px-4 py-2.5 font-medium">{r.tender_name}{r.tender_code && <span className="text-xs text-gray-400 ml-1">{r.tender_code}</span>}</td>
                  <td className="px-4 py-2.5 text-gray-500">{r.requester_name ?? "-"}</td>
                  <td className="px-4 py-2.5 text-gray-500">{r.head_name ?? "-"}</td>
                  <td className="px-4 py-2.5"><span className={`text-xs rounded px-1.5 py-0.5 ${st[1]}`}>{st[0]}</span>
                    {r.reject_reason && <div className="text-xs text-red-500 mt-0.5">{r.reject_reason}</div>}</td>
                  <td className="px-4 py-2.5 text-xs">{r.parse_low_confidence ? <span className="text-amber-600">低置信·待人工</span> : r.tender_extract ? <span className="text-green-700">已抽取</span> : "-"}</td>
                  <td className="px-4 py-2.5 text-xs text-gray-400">{fmtTime(r.time)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!reqs.isLoading && !reqs.data?.data?.length && (
          <div className="p-8 text-sm text-gray-400 text-center">暂无投标申请（发起后投标部受理 → 分配制作 → 审定 → 同步 CRM → 递交）</div>
        )}
      </div>

      {detailId && d && (
        <div className="bg-white rounded-lg shadow p-4 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="font-medium text-sm">P27 详情 · {d.tender_name} <span className={`text-xs rounded px-1.5 py-0.5 ${ST[d.status]?.[1]}`}>{ST[d.status]?.[0]}</span></h3>
            <button className="text-xs border rounded px-2 py-1 hover:bg-gray-50" onClick={() => setDetailId(null)}>收起</button>
          </div>

          {/* 状态机操作条（〔T22〕按当前态渲染；受理/审定/递交=负责人，提交=成员） */}
          <div className="flex gap-2 text-xs flex-wrap">
            {d.status === 0 && <button className="border rounded px-2 py-1 hover:bg-gray-50" onClick={() => act.mutate({ path: `requests/${d.id}/accept`, body: {} })}>受理（→制作中）</button>}
            {d.status === 0 && <button className="border rounded px-2 py-1 text-red-600 hover:bg-red-50" onClick={() => { const reason = prompt("拒绝受理理由："); if (reason) act.mutate({ path: `requests/${d.id}/close`, body: { target: 20, reason } }); }}>拒绝受理</button>}
            {d.status === 1 && <button className="border rounded px-2 py-1 hover:bg-gray-50" onClick={() => act.mutate({ path: `requests/${d.id}/submit`, body: {} })}>提交审定（→审定中）</button>}
            {d.status === 1 && <button className="border rounded px-2 py-1 hover:bg-gray-50" onClick={() => act.mutate({ path: `requests/${d.id}/close`, body: { target: 21 } })}>撤回</button>}
            {d.status === 2 && <button className="bg-green-600 text-white rounded px-2 py-1" onClick={() => act.mutate({ path: `requests/${d.id}/decide`, body: { decision: "approve" } })}>审定通过（同步 CRM）</button>}
            {d.status === 2 && <button className="border rounded px-2 py-1 text-red-600 hover:bg-red-50" onClick={() => { const reason = prompt("打回理由（必填）："); if (reason) act.mutate({ path: `requests/${d.id}/decide`, body: { decision: "reject", reason } }); }}>打回</button>}
            {d.status === 2 && <button className="border rounded px-2 py-1 hover:bg-gray-50" onClick={() => act.mutate({ path: `requests/${d.id}/close`, body: { target: 21 } })}>撤回</button>}
            {d.status === 3 && <button className="border rounded px-2 py-1 hover:bg-gray-50" onClick={() => act.mutate({ path: `requests/${d.id}/deliver`, body: {} })}>递交（→已递交）</button>}
          </div>

          <div className="flex gap-2 text-sm border-b">
            {([["sections", "分册（P28/P29）"], ["quotes", "报价（P30）"], ["parse", "招标抽取"]] as const).map(([k, label]) => (
              <button key={k} onClick={() => setTab(k)} className={`px-3 py-1.5 ${tab === k ? "border-b-2 border-blue-600 text-blue-600" : "text-gray-500"}`}>{label}</button>
            ))}
          </div>

          {tab === "sections" && (
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-2">
                <div className="flex gap-2 items-center text-xs">
                  <select className="border rounded px-2 py-1" value={secDraft.type} onChange={(e) => setSecDraft({ ...secDraft, type: Number(e.target.value) })}>
                    {Object.entries(SECTION_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                  <span className="text-gray-400">编辑保存即新版本（版本链 P29）</span>
                </div>
                <textarea className="w-full border rounded p-2 text-xs h-40" placeholder="分册内容…" value={secDraft.content} onChange={(e) => setSecDraft({ ...secDraft, content: e.target.value })} />
                <button disabled={secDraft.content.length < 2 || act.isPending}
                  onClick={() => act.mutate({ path: `requests/${d.id}/sections`, body: { section_type: secDraft.type, content: secDraft.content } })}
                  className="bg-blue-600 text-white rounded px-3 py-1 text-xs disabled:opacity-50">保存新版本</button>
              </div>
              <div className="space-y-2">
                <div className="text-xs text-gray-400">技术标版本链（勾选两版对比 P29）</div>
                {(techVers.data?.data ?? []).map((v) => (
                  <div key={v.id} className={`border rounded p-2 text-xs ${compare.includes(v.version) ? "border-blue-500" : ""}`}>
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={compare.includes(v.version)}
                        onChange={(e) => setCompare(e.target.checked ? [...compare, v.version].slice(-2) : compare.filter((x) => x !== v.version))} />
                      <span className="font-medium">v{v.version}</span>
                      <span className="text-gray-400">{v.creator_name} · {fmtTime(v.time)}</span>
                    </label>
                    <div className={`mt-1 text-gray-600 ${compare.length === 2 && !compare.includes(v.version) ? "opacity-40" : ""}`}>{v.content.slice(0, 120)}</div>
                  </div>
                ))}
                {compare.length === 2 && (
                  <div className="text-xs text-blue-700 bg-blue-50 rounded px-2 py-1">
                    P29 对比：v{compare[0]} ↔ v{compare[1]}（差异视图随 I7 富文本；当前并排展示）
                  </div>
                )}
              </div>
            </div>
          )}

          {tab === "quotes" && (
            <div className="space-y-3">
              <div className="flex gap-2 items-center text-xs">
                <input className="border rounded px-2 py-1 w-40" type="number" placeholder="报价金额（元）" value={quoteDraft} onChange={(e) => setQuoteDraft(e.target.value)} />
                <button disabled={!(Number(quoteDraft) > 0) || act.isPending}
                  onClick={() => act.mutate({ path: `requests/${d.id}/quotes`, body: { amount: Number(quoteDraft) } })}
                  className="bg-blue-600 text-white rounded px-3 py-1 disabled:opacity-50">录入报价（新版本）</button>
                <span className="text-gray-400">审定通过（status=2）才对销售可见〔R15〕</span>
              </div>
              <table className="w-full text-xs">
                <thead className="bg-gray-50 text-gray-500"><tr><th className="text-left px-2 py-1">版本</th><th className="text-left px-2 py-1">金额</th><th className="text-left px-2 py-1">状态</th><th className="text-left px-2 py-1">审定人</th><th className="text-left px-2 py-1">操作（P30 人工把关）</th></tr></thead>
                <tbody>
                  {(d.quotes ?? []).map((q) => (
                    <tr key={q.id} className="border-t">
                      <td className="px-2 py-1.5">v{q.version}</td>
                      <td className="px-2 py-1.5">{q.amount.toLocaleString()} 元</td>
                      <td className="px-2 py-1.5">{q.status === 2 ? <span className="text-green-700">已审定</span> : q.status === 1 ? <span className="text-amber-600">待审定</span> : "草稿"}</td>
                      <td className="px-2 py-1.5 text-gray-500">{q.reviewer_name ?? "-"}</td>
                      <td className="px-2 py-1.5 space-x-2">
                        {q.status === 0 && d.can_head && <button className="text-blue-600 hover:underline" onClick={() => act.mutate({ path: `quotes/${q.id}/submit`, body: {} })}>提交审定</button>}
                        {q.status === 1 && d.can_head && <button className="text-green-700 hover:underline" onClick={() => act.mutate({ path: `quotes/${q.id}/review`, body: { decision: "approve" } })}>审定通过</button>}
                        {q.status === 1 && d.can_head && <button className="text-red-600 hover:underline" onClick={() => { const r = prompt("打回理由："); if (r != null) act.mutate({ path: `quotes/${q.id}/review`, body: { decision: "reject", reason: r } }); }}>打回</button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="text-[10px] text-gray-400">报价审定属 global_forbidden（〔R16〕人工把关点）——本页无 AI 写入路径</div>
            </div>
          )}

          {tab === "parse" && (
            <div className="text-xs space-y-2">
              {d.tender_extract ? (
                <pre className="bg-gray-50 rounded p-3 whitespace-pre-wrap overflow-auto max-h-64">{JSON.stringify(d.tender_extract, null, 2)}</pre>
              ) : (
                <div className="text-gray-400">尚未解析——在「文件」上传招标文件后于 /bid/docs 登记（purpose=tender）触发抽取</div>
              )}
              {d.parse_low_confidence && <div className="text-amber-700 bg-amber-50 rounded px-2 py-1">低置信：字段缺失 ≥2 或需 OCR——转人工兜底队列</div>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
