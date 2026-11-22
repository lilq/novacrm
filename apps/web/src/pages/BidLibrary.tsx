/** 三库与模板（I6；P32 资质/业绩/技术 + P34 模板管理）。
 * 资质：60/30 天到期预警（rules/qualify_expiry_warn 落时间线）；〔R43〕已过期对 AI 检索与标书引用不可见（only_valid）。 */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";

interface QualifyRow {
  id: string; qtype: number; name: string; position?: string | null; cert_type?: string | null;
  cert_level?: string | null; issuer?: string | null; cert_no?: string | null;
  expired_at: string; valid: boolean; warn_level: number | null; status: number;
}
interface PerfRow {
  id: string; project_name: string; customer_name?: string | null; contract_amount?: number | null;
  area?: number | null; height?: number | null; span?: number | null; sign_date?: string | null;
  complete_date?: string | null; role?: string | null; awards?: string[] | null;
}
interface TechRow { id: string; title: string; category_path?: string | null; file_id?: string | null; summary?: string | null }
interface TplRow { id: string; name: string; section_type: number; file_id?: string | null; latest_version: number }

const TABS = [["qualify", "资质库"], ["performance", "业绩库"], ["tech", "技术库"], ["tpl", "模板（P34）"]] as const;
type TabKey = (typeof TABS)[number][0];

export default function BidLibrary() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const [tab, setTab] = useState<TabKey>("qualify");
  const [onlyValid, setOnlyValid] = useState(false);
  const [qForm, setQForm] = useState({ qtype: 1, name: "", cert_type: "", issuer: "", expired_at: "" });
  const [pForm, setPForm] = useState({ project_name: "", customer_name: "", contract_amount: "", role: "总包" });
  const [tForm, setTForm] = useState({ title: "", category_path: "", summary: "" });
  const [tplForm, setTplForm] = useState({ name: "", section_type: 3 });

  const qualify = useQuery({ queryKey: ["bid-qualify", onlyValid], queryFn: () => api.get<QualifyRow[]>(`/bid/qualify?only_valid=${onlyValid}`) });
  const perf = useQuery({ queryKey: ["bid-perf"], queryFn: () => api.get<PerfRow[]>("/bid/performance") });
  const tech = useQuery({ queryKey: ["bid-tech"], queryFn: () => api.get<TechRow[]>("/bid/tech") });
  const tpl = useQuery({ queryKey: ["bid-tpl"], queryFn: () => api.get<TplRow[]>("/bid/templates") });

  const create = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) => api.post(`/bid/${path}`, body),
    onSuccess: () => { setMsg(null); void qc.invalidateQueries({ queryKey: ["bid-qualify"] }); void qc.invalidateQueries({ queryKey: ["bid-perf"] }); void qc.invalidateQueries({ queryKey: ["bid-tech"] }); void qc.invalidateQueries({ queryKey: ["bid-tpl"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "录入失败"),
  });

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">三库与模板 <span className="text-xs text-gray-400 font-normal">P32 资质 / 业绩 / 技术 · P34 模板 · 资质到期预警 60/30 天（rules/）</span></h2>
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}

      <div className="flex gap-2 text-sm">
        {TABS.map(([k, label]) => (
          <button key={k} onClick={() => setTab(k)} className={`px-3 py-1.5 rounded ${tab === k ? "bg-blue-600 text-white" : "bg-white border hover:bg-gray-50"}`}>{label}</button>
        ))}
      </div>

      {tab === "qualify" && (
        <div className="space-y-3">
          <div className="bg-white rounded-lg shadow p-3 flex gap-2 items-end text-sm flex-wrap">
            <select className="border rounded px-2 py-1.5" value={qForm.qtype} onChange={(e) => setQForm({ ...qForm, qtype: Number(e.target.value) })}>
              <option value={1}>公司资质</option><option value={2}>人员资质</option>
            </select>
            <input className="border rounded px-2 py-1.5 w-44" placeholder="名称 *" value={qForm.name} onChange={(e) => setQForm({ ...qForm, name: e.target.value })} />
            <input className="border rounded px-2 py-1.5 w-44" placeholder="证书类型" value={qForm.cert_type} onChange={(e) => setQForm({ ...qForm, cert_type: e.target.value })} />
            <input className="border rounded px-2 py-1.5 w-40" placeholder="发证机关" value={qForm.issuer} onChange={(e) => setQForm({ ...qForm, issuer: e.target.value })} />
            <input className="border rounded px-2 py-1.5" type="date" value={qForm.expired_at} onChange={(e) => setQForm({ ...qForm, expired_at: e.target.value })} />
            <button disabled={!qForm.name || !qForm.expired_at || create.isPending}
              onClick={() => create.mutate({ path: "qualify", body: { ...qForm, expired_at: `${qForm.expired_at}T00:00:00Z` } })}
              className="bg-blue-600 text-white rounded px-3 py-1.5 disabled:opacity-50">录入资质</button>
            <label className="flex items-center gap-1 text-xs text-gray-500">
              <input type="checkbox" checked={onlyValid} onChange={(e) => setOnlyValid(e.target.checked)} /> 仅有效（〔R43〕AI 引用口径）
            </label>
          </div>
          <div className="bg-white rounded-lg shadow overflow-hidden">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-gray-500"><tr>
                <th className="text-left px-4 py-2.5">名称</th><th className="text-left px-4 py-2.5">类型</th>
                <th className="text-left px-4 py-2.5">到期日</th><th className="text-left px-4 py-2.5">状态/预警</th>
              </tr></thead>
              <tbody>
                {(qualify.data?.data ?? []).map((r) => (
                  <tr key={r.id} className="border-t">
                    <td className="px-4 py-2.5 font-medium">{r.name}<span className="text-xs text-gray-400 ml-1">{r.qtype === 2 ? "（人员）" : ""}</span></td>
                    <td className="px-4 py-2.5 text-gray-500">{r.cert_type ?? "-"}</td>
                    <td className="px-4 py-2.5">{r.expired_at?.slice(0, 10)}</td>
                    <td className="px-4 py-2.5">
                      {!r.valid ? <span className="text-xs rounded px-1.5 py-0.5 bg-red-100 text-red-700">已过期·检索不可见〔R43〕</span>
                        : r.warn_level ? <span className={`text-xs rounded px-1.5 py-0.5 ${r.warn_level === 30 ? "bg-red-100 text-red-700" : "bg-amber-100 text-amber-700"}`}>{r.warn_level} 天内到期</span>
                        : <span className="text-xs rounded px-1.5 py-0.5 bg-green-100 text-green-700">有效</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!qualify.data?.data?.length && <div className="p-6 text-sm text-gray-400 text-center">暂无资质记录</div>}
          </div>
        </div>
      )}

      {tab === "performance" && (
        <div className="space-y-3">
          <div className="bg-white rounded-lg shadow p-3 flex gap-2 items-end text-sm flex-wrap">
            <input className="border rounded px-2 py-1.5 w-52" placeholder="项目名称 *" value={pForm.project_name} onChange={(e) => setPForm({ ...pForm, project_name: e.target.value })} />
            <input className="border rounded px-2 py-1.5 w-40" placeholder="业主" value={pForm.customer_name} onChange={(e) => setPForm({ ...pForm, customer_name: e.target.value })} />
            <input className="border rounded px-2 py-1.5 w-36" type="number" placeholder="合同额（元）" value={pForm.contract_amount} onChange={(e) => setPForm({ ...pForm, contract_amount: e.target.value })} />
            <select className="border rounded px-2 py-1.5" value={pForm.role} onChange={(e) => setPForm({ ...pForm, role: e.target.value })}>
              <option>总包</option><option>分包</option>
            </select>
            <button disabled={!pForm.project_name || create.isPending}
              onClick={() => create.mutate({ path: "performance", body: { ...pForm, contract_amount: pForm.contract_amount ? Number(pForm.contract_amount) : null } })}
              className="bg-blue-600 text-white rounded px-3 py-1.5 disabled:opacity-50">录入业绩</button>
          </div>
          <div className="bg-white rounded-lg shadow overflow-hidden">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-gray-500"><tr>
                <th className="text-left px-4 py-2.5">项目</th><th className="text-left px-4 py-2.5">业主</th>
                <th className="text-left px-4 py-2.5">合同额</th><th className="text-left px-4 py-2.5">角色</th>
              </tr></thead>
              <tbody>
                {(perf.data?.data ?? []).map((r) => (
                  <tr key={r.id} className="border-t">
                    <td className="px-4 py-2.5 font-medium">{r.project_name}</td>
                    <td className="px-4 py-2.5 text-gray-500">{r.customer_name ?? "-"}</td>
                    <td className="px-4 py-2.5">{r.contract_amount != null ? `${r.contract_amount.toLocaleString()} 元` : "-"}</td>
                    <td className="px-4 py-2.5 text-gray-500">{r.role ?? "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!perf.data?.data?.length && <div className="p-6 text-sm text-gray-400 text-center">暂无业绩记录</div>}
          </div>
        </div>
      )}

      {tab === "tech" && (
        <div className="space-y-3">
          <div className="bg-white rounded-lg shadow p-3 flex gap-2 items-end text-sm flex-wrap">
            <input className="border rounded px-2 py-1.5 w-52" placeholder="标题 *" value={tForm.title} onChange={(e) => setTForm({ ...tForm, title: e.target.value })} />
            <input className="border rounded px-2 py-1.5 w-44" placeholder="分类路径（如 技术/幕墙）" value={tForm.category_path} onChange={(e) => setTForm({ ...tForm, category_path: e.target.value })} />
            <input className="border rounded px-2 py-1.5 w-64" placeholder="摘要" value={tForm.summary} onChange={(e) => setTForm({ ...tForm, summary: e.target.value })} />
            <button disabled={!tForm.title || create.isPending}
              onClick={() => create.mutate({ path: "tech", body: tForm })}
              className="bg-blue-600 text-white rounded px-3 py-1.5 disabled:opacity-50">录入技术文档</button>
          </div>
          <div className="bg-white rounded-lg shadow overflow-hidden">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-gray-500"><tr><th className="text-left px-4 py-2.5">标题</th><th className="text-left px-4 py-2.5">分类</th><th className="text-left px-4 py-2.5">摘要</th></tr></thead>
              <tbody>
                {(tech.data?.data ?? []).map((r) => (
                  <tr key={r.id} className="border-t">
                    <td className="px-4 py-2.5 font-medium">{r.title}</td>
                    <td className="px-4 py-2.5 text-gray-500">{r.category_path ?? "-"}</td>
                    <td className="px-4 py-2.5 text-gray-500 text-xs">{(r.summary ?? "-").slice(0, 60)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!tech.data?.data?.length && <div className="p-6 text-sm text-gray-400 text-center">暂无技术文档</div>}
          </div>
        </div>
      )}

      {tab === "tpl" && (
        <div className="space-y-3">
          <div className="bg-white rounded-lg shadow p-3 flex gap-2 items-end text-sm">
            <input className="border rounded px-2 py-1.5 w-52" placeholder="模板名称 *" value={tplForm.name} onChange={(e) => setTplForm({ ...tplForm, name: e.target.value })} />
            <select className="border rounded px-2 py-1.5" value={tplForm.section_type} onChange={(e) => setTplForm({ ...tplForm, section_type: Number(e.target.value) })}>
              <option value={1}>商务标</option><option value={2}>资信标</option><option value={3}>技术标</option>
            </select>
            <button disabled={!tplForm.name || create.isPending}
              onClick={() => create.mutate({ path: "templates", body: tplForm })}
              className="bg-blue-600 text-white rounded px-3 py-1.5 disabled:opacity-50">新增模板（负责人）</button>
          </div>
          <div className="bg-white rounded-lg shadow overflow-hidden">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-gray-500"><tr><th className="text-left px-4 py-2.5">名称</th><th className="text-left px-4 py-2.5">分册</th><th className="text-left px-4 py-2.5">登记时间</th></tr></thead>
              <tbody>
                {(tpl.data?.data ?? []).map((r) => (
                  <tr key={r.id} className="border-t">
                    <td className="px-4 py-2.5 font-medium">{r.name}</td>
                    <td className="px-4 py-2.5 text-gray-500">{r.section_type === 1 ? "商务标" : r.section_type === 2 ? "资信标" : "技术标"}</td>
                    <td className="px-4 py-2.5 text-gray-400 text-xs">{fmtTime(new Date().toISOString())}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!tpl.data?.data?.length && <div className="p-6 text-sm text-gray-400 text-center">暂无模板</div>}
          </div>
        </div>
      )}
    </div>
  );
}
