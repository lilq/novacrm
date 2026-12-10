/** 三库与模板（I6；P32 资质/业绩/技术 + P34 模板管理 + P33 招标信息）。
 * 资质：60/30 天到期预警（rules/qualify_expiry_warn 落时间线）；〔R43〕已过期对 AI 检索与标书引用不可见（only_valid）。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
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
interface TplRow { id: string; name: string; section_type: number; file_id?: string | null; latest_version: number; time?: string }
interface TenderingRow {
  id: string; opp_id: string; tender_time?: string | null;
  earnest_money?: number | null; evaluate?: string | null; competitor?: string | null;
  due_days?: number | null; notice_url?: string | null;
}

const TABS = [["qualify", "资质库"], ["performance", "业绩库"], ["tech", "技术库"], ["tpl", "模板（P34）"], ["tendering", "招标信息（P33）"]] as const;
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
  const [tnForm, setTnForm] = useState({ opp_id: "", tender_time: "", earnest_money: "", competitor: "", notice_url: "" });

  const qualify = useQuery({ queryKey: ["bid-qualify", onlyValid], queryFn: () => api.get<QualifyRow[]>(`/bid/qualify?only_valid=${onlyValid}`) });
  const perf = useQuery({ queryKey: ["bid-perf"], queryFn: () => api.get<PerfRow[]>("/bid/performance") });
  const tech = useQuery({ queryKey: ["bid-tech"], queryFn: () => api.get<TechRow[]>("/bid/tech") });
  const tpl = useQuery({ queryKey: ["bid-tpl"], queryFn: () => api.get<TplRow[]>("/bid/templates") });
  const tendering = useQuery({ queryKey: ["bid-tendering"], enabled: tab === "tendering", queryFn: () => api.get<{ info: TenderingRow[] }>("/bid/tendering") });
  const opps = useQuery({ queryKey: ["opps-for-lib"], enabled: tab === "tendering", queryFn: () => api.get<{ id: string; project_name: string }[]>("/opportunities?page_size=100") });

  const invalidateAll = () => {
    void qc.invalidateQueries({ queryKey: ["bid-qualify"] });
    void qc.invalidateQueries({ queryKey: ["bid-perf"] });
    void qc.invalidateQueries({ queryKey: ["bid-tech"] });
    void qc.invalidateQueries({ queryKey: ["bid-tpl"] });
    void qc.invalidateQueries({ queryKey: ["bid-tendering"] });
  };

  const create = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) => api.post(`/bid/${path}`, body),
    onSuccess: () => { setMsg(null); invalidateAll(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "录入失败"),
  });
  const patchRow = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) => api.patch(path, body),
    onSuccess: () => { setMsg(null); invalidateAll(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "更新失败"),
  });
  const delRow = useMutation({
    mutationFn: (path: string) => api.del(path),
    onSuccess: () => { setMsg(null); invalidateAll(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "删除失败"),
  });

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">三库与模板 <span className="text-xs text-gray-400 font-normal">P32 资质 / 业绩 / 技术 · P34 模板 · P33 招标信息 · 资质到期预警 60/30 天（rules/）</span></h2>
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}

      <div className="flex gap-2 text-sm">
        {TABS.map(([k, label]) => (
          <Button key={k} onClick={() => setTab(k)} className={`px-3 py-1.5 rounded ${tab === k ? "bg-primary text-white" : "bg-background border hover:bg-secondary"}`}>{label}</Button>
        ))}
      </div>

      {tab === "qualify" && (
        <div className="space-y-3">
          <div className="bg-background rounded-lg shadow p-3 flex gap-2 items-end text-sm flex-wrap">
            <NativeSelect className="border rounded px-2 py-1.5" value={qForm.qtype} onChange={(e) => setQForm({ ...qForm, qtype: Number(e.target.value) })}>
              <option value={1}>公司资质</option><option value={2}>人员资质</option>
            </NativeSelect>
            <Input className="border rounded px-2 py-1.5 w-44" placeholder="名称 *" value={qForm.name} onChange={(e) => setQForm({ ...qForm, name: e.target.value })} />
            <Input className="border rounded px-2 py-1.5 w-44" placeholder="证书类型" value={qForm.cert_type} onChange={(e) => setQForm({ ...qForm, cert_type: e.target.value })} />
            <Input className="border rounded px-2 py-1.5 w-40" placeholder="发证机关" value={qForm.issuer} onChange={(e) => setQForm({ ...qForm, issuer: e.target.value })} />
            <Input className="border rounded px-2 py-1.5" type="date" value={qForm.expired_at} onChange={(e) => setQForm({ ...qForm, expired_at: e.target.value })} />
            <Button disabled={!qForm.name || !qForm.expired_at || create.isPending}
              onClick={() => create.mutate({ path: "qualify", body: { ...qForm, expired_at: `${qForm.expired_at}T00:00:00Z` } })}
              className="bg-primary text-white rounded px-3 py-1.5 disabled:opacity-50">录入资质</Button>
            <label className="flex items-center gap-1 text-xs text-muted-foreground">
              <Input type="checkbox" checked={onlyValid} onChange={(e) => setOnlyValid(e.target.checked)} /> 仅有效（〔R43〕AI 引用口径）
            </label>
          </div>
          <div className="bg-background rounded-lg shadow overflow-hidden">
            <Table className="w-full text-sm">
              <TableHeader className="bg-secondary text-muted-foreground"><TableRow>
                <TableHead className="text-left px-4 py-2.5">名称</TableHead><TableHead className="text-left px-4 py-2.5">类型</TableHead>
                <TableHead className="text-left px-4 py-2.5">到期日</TableHead><TableHead className="text-left px-4 py-2.5">状态/预警</TableHead>
              </TableRow></TableHeader>
              <TableBody>
                {(qualify.data?.data ?? []).map((r) => (
                  <TableRow key={r.id} className="border-t">
                    <TableCell className="px-4 py-2.5 font-medium">{r.name}<span className="text-xs text-gray-400 ml-1">{r.qtype === 2 ? "（人员）" : ""}</span></TableCell>
                    <TableCell className="px-4 py-2.5 text-muted-foreground">{r.cert_type ?? "-"}</TableCell>
                    <TableCell className="px-4 py-2.5">{r.expired_at?.slice(0, 10)}</TableCell>
                    <TableCell className="px-4 py-2.5">
                      {!r.valid ? <span className="text-xs rounded px-1.5 py-0.5 bg-red-100 text-red-700">已过期·检索不可见〔R43〕</span>
                        : r.warn_level ? <span className={`text-xs rounded px-1.5 py-0.5 ${r.warn_level === 30 ? "bg-red-100 text-red-700" : "bg-amber-100 text-amber-700"}`}>{r.warn_level} 天内到期</span>
                        : <span className="text-xs rounded px-1.5 py-0.5 bg-green-100 text-green-700">有效</span>}
                    </TableCell>
                    <TableCell className="px-4 py-2.5 space-x-2 text-xs">
                      <Button className="text-primary hover:underline" onClick={() => {
                        const name = prompt("资质名称：", r.name);
                        if (name == null) return;
                        const exp = prompt("到期日（YYYY-MM-DD）：", r.expired_at?.slice(0, 10));
                        if (exp == null) return;
                        patchRow.mutate({ path: `/bid/qualify/${r.id}`, body: { name, expired_at: `${exp}T00:00:00Z` } });
                      }}>编辑（复审换证）</Button>
                      <Button className="text-destructive hover:underline" onClick={() => { if (confirm(`删除资质「${r.name}」？`)) delRow.mutate(`/bid/qualify/${r.id}`); }}>删除</Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {!qualify.data?.data?.length && <div className="p-6 text-sm text-gray-400 text-center">暂无资质记录</div>}
          </div>
        </div>
      )}

      {tab === "performance" && (
        <div className="space-y-3">
          <div className="bg-background rounded-lg shadow p-3 flex gap-2 items-end text-sm flex-wrap">
            <Input className="border rounded px-2 py-1.5 w-52" placeholder="项目名称 *" value={pForm.project_name} onChange={(e) => setPForm({ ...pForm, project_name: e.target.value })} />
            <Input className="border rounded px-2 py-1.5 w-40" placeholder="业主" value={pForm.customer_name} onChange={(e) => setPForm({ ...pForm, customer_name: e.target.value })} />
            <Input className="border rounded px-2 py-1.5 w-36" type="number" placeholder="合同额（元）" value={pForm.contract_amount} onChange={(e) => setPForm({ ...pForm, contract_amount: e.target.value })} />
            <NativeSelect className="border rounded px-2 py-1.5" value={pForm.role} onChange={(e) => setPForm({ ...pForm, role: e.target.value })}>
              <option>总包</option><option>分包</option>
            </NativeSelect>
            <Button disabled={!pForm.project_name || create.isPending}
              onClick={() => create.mutate({ path: "performance", body: { ...pForm, contract_amount: pForm.contract_amount ? Number(pForm.contract_amount) : null } })}
              className="bg-primary text-white rounded px-3 py-1.5 disabled:opacity-50">录入业绩</Button>
          </div>
          <div className="bg-background rounded-lg shadow overflow-hidden">
            <Table className="w-full text-sm">
              <TableHeader className="bg-secondary text-muted-foreground"><TableRow>
                <TableHead className="text-left px-4 py-2.5">项目</TableHead><TableHead className="text-left px-4 py-2.5">业主</TableHead>
                <TableHead className="text-left px-4 py-2.5">合同额</TableHead><TableHead className="text-left px-4 py-2.5">角色</TableHead>
              </TableRow></TableHeader>
              <TableBody>
                {(perf.data?.data ?? []).map((r) => (
                  <TableRow key={r.id} className="border-t">
                    <TableCell className="px-4 py-2.5 font-medium">{r.project_name}</TableCell>
                    <TableCell className="px-4 py-2.5 text-muted-foreground">{r.customer_name ?? "-"}</TableCell>
                    <TableCell className="px-4 py-2.5">{r.contract_amount != null ? `${r.contract_amount.toLocaleString()} 元` : "-"}</TableCell>
                    <TableCell className="px-4 py-2.5 text-muted-foreground">{r.role ?? "-"}</TableCell>
                    <TableCell className="px-4 py-2.5 space-x-2 text-xs">
                      <Button className="text-primary hover:underline" onClick={() => {
                        const amt = prompt("合同额（元）：", r.contract_amount != null ? String(r.contract_amount) : "");
                        if (amt == null) return;
                        patchRow.mutate({ path: `/bid/performance/${r.id}`, body: { contract_amount: amt ? Number(amt) : null } });
                      }}>编辑</Button>
                      <Button className="text-destructive hover:underline" onClick={() => { if (confirm(`删除业绩「${r.project_name}」？`)) delRow.mutate(`/bid/performance/${r.id}`); }}>删除</Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {!perf.data?.data?.length && <div className="p-6 text-sm text-gray-400 text-center">暂无业绩记录</div>}
          </div>
        </div>
      )}

      {tab === "tech" && (
        <div className="space-y-3">
          <div className="bg-background rounded-lg shadow p-3 flex gap-2 items-end text-sm flex-wrap">
            <Input className="border rounded px-2 py-1.5 w-52" placeholder="标题 *" value={tForm.title} onChange={(e) => setTForm({ ...tForm, title: e.target.value })} />
            <Input className="border rounded px-2 py-1.5 w-44" placeholder="分类路径（如 技术/幕墙）" value={tForm.category_path} onChange={(e) => setTForm({ ...tForm, category_path: e.target.value })} />
            <Input className="border rounded px-2 py-1.5 w-64" placeholder="摘要" value={tForm.summary} onChange={(e) => setTForm({ ...tForm, summary: e.target.value })} />
            <Button disabled={!tForm.title || create.isPending}
              onClick={() => create.mutate({ path: "tech", body: tForm })}
              className="bg-primary text-white rounded px-3 py-1.5 disabled:opacity-50">录入技术文档</Button>
          </div>
          <div className="bg-background rounded-lg shadow overflow-hidden">
            <Table className="w-full text-sm">
              <TableHeader className="bg-secondary text-muted-foreground"><TableRow><TableHead className="text-left px-4 py-2.5">标题</TableHead><TableHead className="text-left px-4 py-2.5">分类</TableHead><TableHead className="text-left px-4 py-2.5">摘要</TableHead></TableRow></TableHeader>
              <TableBody>
                {(tech.data?.data ?? []).map((r) => (
                  <TableRow key={r.id} className="border-t">
                    <TableCell className="px-4 py-2.5 font-medium">{r.title}</TableCell>
                    <TableCell className="px-4 py-2.5 text-muted-foreground">{r.category_path ?? "-"}</TableCell>
                    <TableCell className="px-4 py-2.5 text-muted-foreground text-xs">{(r.summary ?? "-").slice(0, 60)}</TableCell>
                    <TableCell className="px-4 py-2.5 space-x-2 text-xs">
                      <Button className="text-primary hover:underline" onClick={() => {
                        const summary = prompt("摘要：", r.summary ?? "");
                        if (summary == null) return;
                        patchRow.mutate({ path: `/bid/tech/${r.id}`, body: { summary } });
                      }}>编辑</Button>
                      <Button className="text-destructive hover:underline" onClick={() => { if (confirm(`删除技术文档「${r.title}」？`)) delRow.mutate(`/bid/tech/${r.id}`); }}>删除</Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {!tech.data?.data?.length && <div className="p-6 text-sm text-gray-400 text-center">暂无技术文档</div>}
          </div>
        </div>
      )}

      {tab === "tpl" && (
        <div className="space-y-3">
          <div className="bg-background rounded-lg shadow p-3 flex gap-2 items-end text-sm">
            <Input className="border rounded px-2 py-1.5 w-52" placeholder="模板名称 *" value={tplForm.name} onChange={(e) => setTplForm({ ...tplForm, name: e.target.value })} />
            <NativeSelect className="border rounded px-2 py-1.5" value={tplForm.section_type} onChange={(e) => setTplForm({ ...tplForm, section_type: Number(e.target.value) })}>
              <option value={1}>商务标</option><option value={2}>资信标</option><option value={3}>技术标</option>
            </NativeSelect>
            <Button disabled={!tplForm.name || create.isPending}
              onClick={() => create.mutate({ path: "templates", body: tplForm })}
              className="bg-primary text-white rounded px-3 py-1.5 disabled:opacity-50">新增模板（负责人）</Button>
          </div>
          <div className="bg-background rounded-lg shadow overflow-hidden">
            <Table className="w-full text-sm">
              <TableHeader className="bg-secondary text-muted-foreground"><TableRow><TableHead className="text-left px-4 py-2.5">名称</TableHead><TableHead className="text-left px-4 py-2.5">分册</TableHead><TableHead className="text-left px-4 py-2.5">登记时间</TableHead></TableRow></TableHeader>
              <TableBody>
                {(tpl.data?.data ?? []).map((r) => (
                  <TableRow key={r.id} className="border-t">
                    <TableCell className="px-4 py-2.5 font-medium">{r.name}</TableCell>
                    <TableCell className="px-4 py-2.5 text-muted-foreground">{r.section_type === 1 ? "商务标" : r.section_type === 2 ? "资信标" : "技术标"}</TableCell>
                    <TableCell className="px-4 py-2.5 text-gray-400 text-xs">{fmtTime(r.time ?? new Date().toISOString())}</TableCell>
                    <TableCell className="px-4 py-2.5 text-xs">
                      <Button className="text-destructive hover:underline" onClick={() => { if (confirm(`删除模板「${r.name}」？`)) delRow.mutate(`/bid/templates/${r.id}`); }}>删除</Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {!tpl.data?.data?.length && <div className="p-6 text-sm text-gray-400 text-center">暂无模板</div>}
          </div>
        </div>
      )}

      {tab === "tendering" && (
        <div className="space-y-3">
          <div className="bg-background rounded-lg shadow p-3 flex gap-2 items-end text-sm flex-wrap">
            <NativeSelect className="border rounded px-2 py-1.5" value={tnForm.opp_id} onChange={(e) => setTnForm({ ...tnForm, opp_id: e.target.value })}>
              <option value="">选择商机 *</option>
              {(opps.data?.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.project_name}</option>)}
            </NativeSelect>
            <Input className="border rounded px-2 py-1.5" type="datetime-local" value={tnForm.tender_time} onChange={(e) => setTnForm({ ...tnForm, tender_time: e.target.value })} />
            <Input className="border rounded px-2 py-1.5 w-36" type="number" placeholder="保证金（元）" value={tnForm.earnest_money} onChange={(e) => setTnForm({ ...tnForm, earnest_money: e.target.value })} />
            <Input className="border rounded px-2 py-1.5 w-40" placeholder="竞对" value={tnForm.competitor} onChange={(e) => setTnForm({ ...tnForm, competitor: e.target.value })} />
            <Input className="border rounded px-2 py-1.5 w-52" placeholder="公告链接" value={tnForm.notice_url} onChange={(e) => setTnForm({ ...tnForm, notice_url: e.target.value })} />
            <Button disabled={!tnForm.opp_id || create.isPending}
              onClick={() => create.mutate({
                path: "tendering",
                // 雪花 ID 按字符串传（pydantic int 可解析；Number() 丢精度——同 Bid 发起申请的实测教训）
                body: {
                  opp_id: tnForm.opp_id,
                  tender_time: tnForm.tender_time ? new Date(tnForm.tender_time).toISOString() : null,
                  earnest_money: tnForm.earnest_money ? Number(tnForm.earnest_money) : null,
                  competitor: tnForm.competitor || null,
                  notice_url: tnForm.notice_url || null,
                },
              })}
              className="bg-primary text-white rounded px-3 py-1.5 disabled:opacity-50">录入招标信息</Button>
            <span className="text-xs text-gray-400">节点前 7/3/1 天 rules/ 自动提醒（时间线 + 站内信）</span>
          </div>
          <div className="bg-background rounded-lg shadow overflow-hidden">
            <Table className="w-full text-sm">
              <TableHeader className="bg-secondary text-muted-foreground"><TableRow>
                <TableHead className="text-left px-4 py-2.5">商机</TableHead><TableHead className="text-left px-4 py-2.5">投标/开标节点</TableHead>
                <TableHead className="text-left px-4 py-2.5">倒计时</TableHead><TableHead className="text-left px-4 py-2.5">保证金</TableHead>
                <TableHead className="text-left px-4 py-2.5">竞对</TableHead><TableHead className="text-left px-4 py-2.5">公告</TableHead><TableHead></TableHead>
              </TableRow></TableHeader>
              <TableBody>
                {(tendering.data?.data?.info ?? []).map((r) => (
                  <TableRow key={r.id} className="border-t">
                    <TableCell className="px-4 py-2.5 font-medium">{(opps.data?.data ?? []).find((o) => o.id === r.opp_id)?.project_name ?? r.opp_id}</TableCell>
                    <TableCell className="px-4 py-2.5">{r.tender_time ? r.tender_time.slice(0, 16).replace("T", " ") : "-"}</TableCell>
                    <TableCell className="px-4 py-2.5">{r.due_days != null ? (
                      r.due_days <= 1 ? <span className="text-xs rounded px-1.5 py-0.5 bg-red-100 text-red-700">{r.due_days <= 0 ? "已到节点" : `明天（${r.due_days} 天）`}</span>
                        : r.due_days <= 7 ? <span className="text-xs rounded px-1.5 py-0.5 bg-amber-100 text-amber-700">{r.due_days} 天</span>
                        : <span className="text-xs text-muted-foreground">{r.due_days} 天</span>
                    ) : "-"}</TableCell>
                    <TableCell className="px-4 py-2.5">{r.earnest_money != null ? `${r.earnest_money.toLocaleString()} 元` : "-"}</TableCell>
                    <TableCell className="px-4 py-2.5 text-muted-foreground">{r.competitor ?? "-"}</TableCell>
                    <TableCell className="px-4 py-2.5 text-xs">{r.notice_url ? <a className="text-primary hover:underline" href={r.notice_url} target="_blank" rel="noreferrer">公告链接</a> : "-"}</TableCell>
                    <TableCell className="px-4 py-2.5 text-xs">
                      <Button className="text-primary hover:underline" onClick={() => {
                        const t = prompt("投标/开标节点（YYYY-MM-DD HH:MM）：", r.tender_time ? r.tender_time.slice(0, 16) : "");
                        if (t == null) return;
                        patchRow.mutate({
                          path: `/bid/tendering/${r.id}`,
                          body: {
                            opp_id: r.opp_id,
                            tender_time: t ? new Date(t.replace(" ", "T")).toISOString() : null,
                            earnest_money: r.earnest_money ?? null,
                            evaluate: r.evaluate ?? null,
                            competitor: r.competitor ?? null,
                            notice_url: r.notice_url ?? null,
                          },
                        });
                      }}>改节点</Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {!tendering.data?.data?.info?.length && <div className="p-6 text-sm text-gray-400 text-center">暂无招标信息（手工录入公告链接/开标时间/保证金，PRD 5.10 规则 4）</div>}
          </div>
        </div>
      )}
    </div>
  );
}
