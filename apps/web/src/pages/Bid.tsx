/** 投标中心（I6；P26 申请双视角 / P27 项目详情 / P28 分册 / P29 版本对比 / P30 报价审定 /
 * P31 分析报告 / P33 招标视图）。状态机〔T22〕/〔R22〕：0待受理→1制作中→2审定中→3已同步→4已递交；
 * 20拒绝 / 21撤回（仅受理前）。权限矩阵（PRD §3.2）：受理/分配/审定=负责人；制作=被分配投标人员；
 * 递交=发起人；报价审定属 global_forbidden〔R16〕——本页无任何 AI 写入报价路径。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow, Textarea } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AiBadge, CitationChips, DegradedNotice } from "./aiui";
import { BidDiffPanel } from "@/components/BidDiffPanel";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";
interface Assignee { user_id: string; name?: string | null; lead?: boolean }
interface SectionVer { id: string; version: number; status: number; content: string; citations: { field: string; evidence: string }[] | null; creator_name?: string | null; time: string }
interface QuoteRow { id: string; amount: number; version: number; status: number; reviewer_name?: string | null; reviewed_at?: string | null; note?: string | null; creator_name?: string | null }
interface DocRow { id: string; file_id: string; type: number; file_name?: string | null; parse_status: number; parse_detail?: Record<string, unknown> | null; time: string }
interface Req {
  id: string; opp_id: string | null; tender_name: string; tender_code: string | null;
  requester_id: string; requester_name?: string | null; head_name?: string | null; assignees: Assignee[];
  required_time: string | null; status: number; reject_reason: string | null;
  tender_extract?: Record<string, unknown> | null; parse_low_confidence?: boolean; time: string;
  sections?: Record<string, SectionVer[]>; quotes?: QuoteRow[]; docs?: DocRow[];
  assignee_names?: Record<string, string>;
  can_head?: boolean; can_edit?: boolean; is_requester?: boolean;
  /** 递交属商机侧动作（发起人/销售经理/管理员）；由服务端判定，投标线只读（PRD §3.2） */
  can_deliver?: boolean;
}
interface Member { user_id: string | number; realname?: string | null; email?: string | null }
interface ReportRow { id: string; type: number; status: number; sections: Record<string, string>; time?: string }
// C-R03 管道草稿区产物（异步轮询返回面——P2-08）
interface PipelineResult {
  sections: Record<string, { title: string; content: string; citations: { quote: string; source: string }[] }>;
  align_matrix: { requirement: string; status: string; evidence: string }[];
  risk_list: { item: string; severity: string }[];
  rewritten: boolean;
}
const ST: Record<number, [string, string]> = {
  0: ["待受理", "bg-secondary text-muted-foreground"], 1: ["制作中", "bg-blue-100 text-blue-700"],
  2: ["审定中", "bg-amber-100 text-amber-700"], 3: ["已同步", "bg-green-100 text-green-700"],
  4: ["已递交", "bg-emerald-100 text-emerald-700"], 20: ["已拒绝", "bg-red-100 text-red-700"],
  21: ["已撤回", "bg-secondary text-gray-400"],
};
const SECTION_NAMES: Record<number, string> = { 1: "商务标", 2: "资信标", 3: "技术标" };
const PARSE_ST: Record<number, [string, string]> = {
  0: ["待解析", "text-gray-400"], 1: ["解析中…", "text-primary"],
  2: ["已解析", "text-green-700"], 3: ["低置信·待人工", "text-amber-600"], 4: ["解析失败", "text-destructive"],
};

/** 简单行级 diff（P29）：按行最长公共前缀对齐，标出 旧有/新有 行。 */
function lineDiff(a: string, b: string): { old: string[]; new: string[]; common: string[] } {
  const la = a.split("\n").map((x) => x.trim()).filter(Boolean);
  const lb = b.split("\n").map((x) => x.trim()).filter(Boolean);
  const setB = new Set(lb);
  const setA = new Set(la);
  return {
    old: la.filter((x) => !setB.has(x)),
    new: lb.filter((x) => !setA.has(x)),
    common: la.filter((x) => setB.has(x)),
  };
}

/** V3-P1-6：招标文件版面/表格（页码回看；解析失败显式降级）。 */
function TenderLayout({ extract }: { extract?: Record<string, unknown> | null }) {
  const lay = (extract?.layout ?? null) as {
    engine?: string; tables?: number; degraded?: boolean;
    blocks?: { kind?: string; page?: number | null; text?: string }[];
  } | null;
  if (!lay) return null;
  return (
    <div className="text-xs space-y-1 border-t pt-2">
      <div className="text-muted-foreground">
        版面解析：{lay.engine ?? "-"} · 表格 {lay.tables ?? 0} 个
        {lay.degraded ? <span className="text-amber-600">（降级）</span> : <span className="text-green-600">（正常）</span>}
      </div>
      {(lay.blocks ?? []).slice(0, 10).map((b, i) => (
        <div key={i} className="rounded bg-secondary p-1 text-muted-foreground">
          [{b.kind ?? "para"}{b.page ? ` · p${b.page}` : ""}] {(b.text ?? "").slice(0, 140)}
        </div>
      ))}
    </div>
  );
}

export default function Bid() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [view, setView] = useState<"all" | "mine">("all");
  const [detailId, setDetailId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [tab, setTab] = useState<"sections" | "quotes" | "parse" | "comments" | "report">("sections");
  const [form, setForm] = useState({ opp_id: "", tender_name: "", tender_code: "" });
  const [secType, setSecType] = useState(3);
  const [secDraft, setSecDraft] = useState("");
  const [quoteDraft, setQuoteDraft] = useState("");
  const [compare, setCompare] = useState<SectionVer[]>([]); // P29 勾选的两个版本
  const [assignOpen, setAssignOpen] = useState(false);
  const [assignSel, setAssignSel] = useState<string[]>([]);
  const [comment, setComment] = useState("");
  const [manualOpen, setManualOpen] = useState(false);
  const [manual, setManual] = useState({ project_name: "", deadline: "", earnest_money: "", quals: "", scores: "", note: "" });
  const [reportType, setReportType] = useState(1);

  const notify = (kind: "ok" | "err", text: string) => { setMsg({ kind, text }); if (kind === "ok") setTimeout(() => setMsg(null), 4000); };
  const onErr = (e: unknown, fallback: string) => notify("err", e instanceof ApiError ? e.message : fallback);

  const reqs = useQuery({ queryKey: ["bid-reqs", view], queryFn: () => api.get<Req[]>(`/bid/requests?view=${view}`), refetchInterval: 15000 });
  const detail = useQuery({
    queryKey: ["bid-req", detailId], enabled: detailId != null,
    queryFn: () => api.get<Req>(`/bid/requests/${detailId}`),
    refetchInterval: (q) => ((q.state.data?.data?.docs ?? []).some((d) => d.parse_status === 1) ? 5000 : false),
  });
  const opps = useQuery({ queryKey: ["opps-for-bid"], queryFn: () => api.get<{ id: string; project_name: string }[]>("/opportunities?page_size=100") });
  const members = useQuery({ queryKey: ["org-members"], enabled: assignOpen, queryFn: () => api.get<Member[]>("/org/members") });
  const comments = useQuery({
    queryKey: ["bid-comments", detailId], enabled: detailId != null && tab === "comments",
    queryFn: () => api.get<{ id: string; content: string; creator_name?: string | null; time: string; section_id?: string | null }[]>(`/bid/requests/${detailId}/comments`),
  });

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["bid-reqs"] });
    void qc.invalidateQueries({ queryKey: ["bid-req"] });
    void qc.invalidateQueries({ queryKey: ["opps"] });
  };
  const act = useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) => api.post(`/bid/${path}`, body ?? {}),
    onSuccess: (_r, v) => { notify("ok", "操作成功"); refresh(); void v; },
    onError: (e) => onErr(e, "操作失败"),
  });
  const rawAct = useMutation({
    mutationFn: ({ path, body, method }: { path: string; body?: unknown; method: "POST" | "PATCH" | "DELETE" }) =>
      method === "POST" ? api.post(path, body) : method === "PATCH" ? api.patch(path, body) : api.del(path),
    onSuccess: () => { refresh(); },
    onError: (e) => onErr(e, "操作失败"),
  });

  const d = detail.data?.data;
  const reports = useQuery({
    queryKey: ["bid-reports", d?.opp_id], enabled: detailId != null && !!d?.opp_id && tab === "report",
    queryFn: () => api.get<{ reports?: ReportRow[] }>(`/opportunities/${d!.opp_id}`),
    select: (r) => r.data?.reports ?? [],
  });
  const versions = (d?.sections?.[String(secType)] ?? []) as SectionVer[];
  // C-R07 语义 diff 的旧版基准：当前分册最新正式版内容（无则空串）
  const secOldText = versions[0]?.content ?? "";

  const doAssign = () => {
    if (!d) return;
    // 雪花 ID 一律按字符串传（pydantic int 可从字符串解析；Number() 超出 2^53 丢精度，实测致 409）
    act.mutate({ path: `requests/${d.id}/assign`, body: { members: assignSel.map((uid) => {
      const m = (members.data?.data ?? []).find((x) => String(x.user_id) === uid);
      return { user_id: uid, name: m?.realname ?? undefined };
    }) } });
    setAssignOpen(false);
  };

  const uploadTender = async (file: File) => {
    try {
      const up = await api.upload<{ file_id: string }>("/files", (() => {
        const fd = new FormData();
        fd.append("purpose", "tender");
        fd.append("file", file);
        return fd;
      })());
      await api.post("/bid/docs", { file_id: up.file_id, type: 1, request_id: d!.id });
      notify("ok", `已上传并开始解析：${file.name}`);
      refresh();
    } catch (e) { onErr(e, "上传失败"); }
  };

  const draftSection = useMutation({
    mutationFn: () => api.post<{ content: string; warnings?: string[]; citations?: unknown[] }>(`/bid/requests/${d!.id}/sections/draft`, { section_type: secType }),
    onSuccess: (r) => { setSecDraft(r.data.content); notify("ok", "AI 草稿已生成（带引用）——请审核编辑后保存，才会成为正式版本"); },
    onError: (e) => onErr(e, "起草失败"),
  });

  // C-R03 多轮起草管道（pydantic-graph：起草→要求逐条对齐→废标风险→打回一次）——草稿区产物
  // P2-08/§7.12 异步化：入队即返，前端轮询 GET /pipeline/status（file-worker 执行多轮 LLM）
  const pollPipeline = async (id: string, startedAt: number): Promise<PipelineResult | null> => {
    for (;;) {
      if (Date.now() - startedAt > 10 * 60 * 1000) throw new Error("管道执行超时（10 分钟）——请稍后重试或联系运维");
      await new Promise((r) => setTimeout(r, 3000));
      const st = await api.get<{ status: string; nodes: { node: string; status: string }[] } & Partial<PipelineResult>>(
        `/bid/requests/${id}/pipeline/status`);
      if (st.data.status === "done") return st.data as PipelineResult;
      if (st.data.status === "queued" && st.data.nodes?.length === 0 && Date.now() - startedAt > 60_000) {
        throw new Error("管道未被 worker 领取（file-worker 未运行？）——compose 栈需含 file-worker 容器");
      }
    }
  };
  const runPipeline = useMutation({
    // 返回面与旧同步端点同形（{code, data}——JSX 沿用 .data.data；产物经轮询 status 端点取得）
    mutationFn: async (): Promise<{ data: PipelineResult }> => {
      await api.post<{ status: string; run_key: string }>(`/bid/requests/${d!.id}/pipeline/draft`);
      const out = await pollPipeline(d!.id, Date.now());
      if (!out) throw new Error("管道产物为空");
      return { data: out };
    },
    onError: (e) => onErr(e, "管道起草失败"),
  });
  // V3-P1-1：断点续跑（同 run_key 重新入队；已完成节点幂等跳过）
  const resumePipeline = useMutation({
    mutationFn: async (): Promise<{ data: PipelineResult }> => {
      await api.post<{ status: string; run_key: string }>(`/bid/requests/${d!.id}/pipeline/resume`);
      const out = await pollPipeline(d!.id, Date.now());
      if (!out) throw new Error("管道产物为空");
      return { data: out };
    },
    onError: (e) => onErr(e, "断点续跑失败"),
  });

  // C-R07 版本语义差异（结构化 diff + 影响归纳）
  const runDiff = useMutation({
    mutationFn: () => api.post<{ diff: { stats: { added: number; removed: number; changed: number } }; impacts: { point: string; severity: string }[] }>(
      `/bid/sections/semantic-diff`, { old_text: secOldText, new_text: secDraft || secOldText }),
    onError: (e) => onErr(e, "语义对比失败"),
  });

  // C-R03 报价测算（算术由代码做：历史报价分位区间；审定仍由人）
  const runQuoteHint = useMutation({
    mutationFn: () => api.post<{ ok: boolean; band?: [number, number]; band_basis?: string; suggestion?: string;
                                 stats?: { history_count: number; p25?: number; p50?: number }; reason?: string }>(
      `/bid/requests/${d!.id}/quote-hint`),
    onError: (e) => onErr(e, "报价测算失败"),
  });

  const draftReport = useMutation({
    mutationFn: () => api.post(`/opportunities/${d!.opp_id}/win-loss-report/draft`, { type: reportType }),
    onSuccess: () => { notify("ok", "AI 报告草稿已生成（status=0）——人工确认归档后才生效"); void qc.invalidateQueries({ queryKey: ["bid-reports"] }); },
    onError: (e) => onErr(e, "起草失败"),
  });

  const confirmManual = () => {
    const body: Record<string, unknown> = { note: manual.note || undefined };
    if (manual.project_name) body.project_name = manual.project_name;
    if (manual.deadline) body.deadline = new Date(manual.deadline).toISOString();
    if (manual.earnest_money) body.earnest_money = Number(manual.earnest_money);
    if (manual.quals) body.qualifications = manual.quals.split(/[\n;；]/).map((x) => x.trim()).filter(Boolean);
    if (manual.scores) body.score_points = manual.scores.split(/[\n;；]/).map((x) => x.trim()).filter(Boolean);
    act.mutate({ path: `requests/${d!.id}/extract/confirm`, body });
    setManualOpen(false);
  };

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h2 className="text-lg font-semibold">投标中心 <span className="text-xs text-gray-400 font-normal">P26 申请 / P27 项目 / P28 分册 / P29 对比 / P30 报价 / P31 报告 / P33 招标视图</span></h2>
        <Button onClick={() => setCreating(!creating)}>+ 发起投标申请</Button>
      </div>
      {msg && <div className={`text-sm rounded px-3 py-2 ${msg.kind === "ok" ? "text-green-800 bg-green-50" : "text-red-700 bg-red-50"}`}>{msg.text}</div>}

      {creating && (
        <div className="bg-background rounded-lg shadow p-3 flex gap-2 items-end text-sm">
          <NativeSelect className="border rounded px-2 py-1.5" value={form.opp_id} onChange={(e) => setForm({ ...form, opp_id: e.target.value })}>
            <option value="">选择商机 *</option>
            {(opps.data?.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.project_name}</option>)}
          </NativeSelect>
          <Input className="border rounded px-2 py-1.5 w-56" placeholder="招标/项目名称 *" value={form.tender_name} onChange={(e) => setForm({ ...form, tender_name: e.target.value })} />
          <Input className="border rounded px-2 py-1.5 w-40" placeholder="招标编号" value={form.tender_code} onChange={(e) => setForm({ ...form, tender_code: e.target.value })} />
          <Button disabled={!form.opp_id || form.tender_name.length < 2 || act.isPending}
            onClick={() => act.mutate({ path: "requests", body: form })}
            className="bg-primary text-white rounded px-3 py-1.5 disabled:opacity-50">提交申请</Button>
        </div>
      )}

      <div className="flex gap-2 text-sm">
        {(["all", "mine"] as const).map((v) => (
          <Button key={v} onClick={() => setView(v)}
            className={`px-3 py-1.5 rounded ${view === v ? "bg-primary text-white" : "bg-background border hover:bg-secondary"}`}>
            {v === "all" ? "全部（负责人视角）" : "我的（发起/被分配）"}
          </Button>
        ))}
      </div>

      <div className="bg-background rounded-lg shadow overflow-hidden">
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow><TableHead className="text-left px-4 py-2.5">招标名称</TableHead><TableHead className="text-left px-4 py-2.5">发起人</TableHead>
              <TableHead className="text-left px-4 py-2.5">负责人</TableHead><TableHead className="text-left px-4 py-2.5">投标人员</TableHead>
              <TableHead className="text-left px-4 py-2.5">状态</TableHead><TableHead className="text-left px-4 py-2.5">解析</TableHead>
              <TableHead className="text-left px-4 py-2.5">时间</TableHead></TableRow>
          </TableHeader>
          <TableBody>
            {(reqs.data?.data ?? []).map((r) => {
              const st = ST[r.status] ?? ["?", "bg-secondary"];
              return (
                <TableRow key={r.id} className={`border-t hover:bg-secondary cursor-pointer ${detailId === r.id ? "bg-blue-50" : ""}`}
                  onClick={() => { setDetailId(r.id); setCompare([]); setTab("sections"); }}>
                  <TableCell className="px-4 py-2.5 font-medium">{r.tender_name}{r.tender_code && <span className="text-xs text-gray-400 ml-1">{r.tender_code}</span>}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{r.requester_name ?? "-"}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground">{r.head_name ?? "-"}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground text-xs">{(r.assignees ?? []).map((a) => a.name ?? a.user_id).join("、") || "-"}</TableCell>
                  <TableCell className="px-4 py-2.5"><span className={`text-xs rounded px-1.5 py-0.5 ${st[1]}`}>{st[0]}</span>
                    {r.reject_reason && <div className="text-xs text-destructive mt-0.5">{r.reject_reason}</div>}</TableCell>
                  <TableCell className="px-4 py-2.5 text-xs">{r.parse_low_confidence ? <span className="text-amber-600">低置信·待人工</span> : r.tender_extract ? <span className="text-green-700">已抽取</span> : "-"}</TableCell>
                  <TableCell className="px-4 py-2.5 text-xs text-gray-400">{fmtTime(r.time)}</TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
        {!reqs.isLoading && !reqs.data?.data?.length && (
          <div className="p-8 text-sm text-gray-400 text-center">暂无投标申请（发起后投标部受理 → 分配制作 → 审定 → 同步 CRM → 递交）</div>
        )}
      </div>

      {detailId && d && (
        <div className="bg-background rounded-lg shadow p-4 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="font-medium text-sm">P27 详情 · {d.tender_name} <span className={`text-xs rounded px-1.5 py-0.5 ${ST[d.status]?.[1]}`}>{ST[d.status]?.[0]}</span></h3>
            <div className="flex gap-2">
              {d.status >= 1 && d.status <= 4 && (
                <Button className="text-xs border rounded px-2 py-1 hover:bg-secondary"
                  onClick={() => rawAct.mutate({ path: `/bid/requests/${d.id}/export-pdf`, method: "POST" })}
                  disabled={rawAct.isPending}>导出标书 PDF（P31/P29）</Button>
              )}
              <Button className="text-xs border rounded px-2 py-1 hover:bg-secondary" onClick={() => setDetailId(null)}>收起</Button>
            </div>
          </div>

          {/* 状态机操作条（〔T22〕/〔R22〕+ PRD §3.2 权限矩阵按当前用户渲染） */}
          <div className="flex gap-2 text-xs flex-wrap">
            {d.can_head && d.status === 0 && <Button className="bg-primary text-white rounded px-2 py-1" onClick={() => act.mutate({ path: `requests/${d.id}/accept` })}>受理（→制作中，商机自动进投标中）</Button>}
            {d.can_head && d.status === 0 && <Button className="border rounded px-2 py-1 text-destructive hover:bg-red-50" onClick={() => { const reason = prompt("拒绝受理理由（必填）："); if (reason?.trim()) act.mutate({ path: `requests/${d.id}/close`, body: { target: 20, reason } }); }}>拒绝受理</Button>}
            {d.is_requester && d.status === 0 && <Button className="border rounded px-2 py-1 hover:bg-secondary" onClick={() => act.mutate({ path: `requests/${d.id}/close`, body: { target: 21 } })}>撤回（受理前）</Button>}
            {d.can_head && d.status === 1 && <Button className="border rounded px-2 py-1 hover:bg-secondary" onClick={() => { setAssignOpen(!assignOpen); setAssignSel((d.assignees ?? []).map((a) => String(a.user_id))); }}>分配投标人员</Button>}
            {d.can_edit && d.status === 1 && <Button className="bg-primary text-white rounded px-2 py-1" onClick={() => act.mutate({ path: `requests/${d.id}/submit` })}>提交审定（→审定中）</Button>}
            {d.can_head && d.status === 2 && <Button className="bg-green-600 text-white rounded px-2 py-1" onClick={() => act.mutate({ path: `requests/${d.id}/decide`, body: { decision: "approve" } })}>审定通过（同步 CRM）</Button>}
            {d.can_head && d.status === 2 && <Button className="border rounded px-2 py-1 text-destructive hover:bg-red-50" onClick={() => { const reason = prompt("打回理由（必填）："); if (reason?.trim()) act.mutate({ path: `requests/${d.id}/decide`, body: { decision: "reject", reason } }); }}>打回</Button>}
            {d.can_deliver && d.status === 3 && <Button className="bg-emerald-600 text-white rounded px-2 py-1" onClick={() => act.mutate({ path: `requests/${d.id}/deliver` })}>递交（→已递交；营销线动作）</Button>}
            {d.status === 20 && d.reject_reason && <span className="text-xs text-destructive">拒绝理由：{d.reject_reason}</span>}
          </div>
          {assignOpen && d.can_head && (
            <div className="border rounded p-3 space-y-2 text-xs bg-secondary">
              <div className="text-muted-foreground">选择投标人员（可多选，第一人为牵头可再指定）：</div>
              <div className="flex flex-wrap gap-2 max-h-32 overflow-auto">
                {(members.data?.data ?? []).map((m) => (
                  <label key={m.user_id} className="flex items-center gap-1 border rounded px-2 py-1 bg-background">
                    <Input type="checkbox" checked={assignSel.includes(String(m.user_id))}
                      onChange={(e) => setAssignSel(e.target.checked ? [...assignSel, String(m.user_id)] : assignSel.filter((x) => x !== String(m.user_id)))} />
                    {m.realname || m.email || m.user_id}
                  </label>
                ))}
              </div>
              <Button className="bg-primary text-white rounded px-3 py-1" onClick={doAssign} disabled={!assignSel.length || act.isPending}>保存分配（覆盖式）</Button>
            </div>
          )}

          <div className="flex gap-2 text-sm border-b">
            {([["sections", "分册（P28/P29）"], ["quotes", "报价（P30）"], ["parse", "招标抽取"], ["comments", "评论"], ["report", "分析报告（P31）"]] as const).map(([k, label]) => (
              <Button key={k} onClick={() => setTab(k)} className={`px-3 py-1.5 ${tab === k ? "border-b-2 border-primary text-primary" : "text-muted-foreground"}`}>{label}</Button>
            ))}
          </div>

          {tab === "sections" && (
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-2">
                <div className="flex gap-2 items-center text-xs">
                  <NativeSelect className="border rounded px-2 py-1" value={secType} onChange={(e) => { setSecType(Number(e.target.value)); setSecDraft(""); setCompare([]); }}>
                    {Object.entries(SECTION_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </NativeSelect>
                  {d.can_edit && (
                    <>
                    <Button className="border rounded px-2 py-1 hover:bg-secondary disabled:opacity-50" disabled={draftSection.isPending}
                      onClick={() => draftSection.mutate()}>AI 起草{draftSection.isPending ? "…" : "（带引用）"}</Button>
                      <Button
                        onClick={() => runPipeline.mutate()}
                        disabled={runPipeline.isPending}
                        className="px-3 py-1.5 border rounded text-sm hover:bg-indigo-50 text-indigo-700"
                        title="C-R03：起草→要求逐条对齐→废标风险→打回一次（草稿区）">
                        ✦ 多轮管道{runPipeline.isPending ? "…" : "（对齐+风险）"}
                      </Button>
                      <Button
                        onClick={() => resumePipeline.mutate()}
                        disabled={resumePipeline.isPending}
                        className="px-3 py-1.5 border rounded text-sm hover:bg-secondary text-foreground"
                        title="V3-P1-1：同 run_key 断点续跑，已完成节点不重跑">
                        断点续跑{resumePipeline.isPending ? "…" : ""}
                      </Button>
                      <Button
                        onClick={() => runDiff.mutate()}
                        disabled={runDiff.isPending}
                        className="px-3 py-1.5 border rounded text-sm hover:bg-secondary text-foreground"
                        title="C-R07：当前编辑 vs 最新正式版 的语义差异与影响归纳">
                        语义对比{runDiff.isPending ? "…" : ""}
                      </Button>
                      <Button
                        onClick={() => runQuoteHint.mutate()}
                        disabled={runQuoteHint.isPending}
                        className="px-3 py-1.5 border rounded text-sm hover:bg-amber-50 text-amber-700"
                        title="C-R03：历史报价分位区间（算术由代码做）——审定仍由人">
                        报价测算{runQuoteHint.isPending ? "…" : ""}
                      </Button>
                    </>
                  )}
                  <span className="text-gray-400">负责人保存即审定；投标人员保存为草稿</span>
                </div>
                <Textarea className="w-full border rounded p-2 text-xs h-40" placeholder="分册内容…" value={secDraft} onChange={(e) => setSecDraft(e.target.value)} />
                <BidDiffPanel oldText={secOldText} newText={secDraft} onApply={setSecDraft} />
                {d.can_edit && (
                  <Button disabled={secDraft.trim().length < 2 || act.isPending}
                    onClick={() => act.mutate({ path: `requests/${d.id}/sections`, body: { section_type: secType, content: secDraft } })}
                    className="bg-primary text-white rounded px-3 py-1 text-xs disabled:opacity-50">保存新版本</Button>
                )}
                {draftSection.data?.data?.warnings?.length ? (
                  <div className="text-xs text-amber-700 bg-amber-50 rounded p-2 space-y-1">
                    {draftSection.data.data.warnings.map((w, i) => <div key={i}>⚠ {w}</div>)}
                  </div>
                ) : null}
                {((draftSection.data?.data?.citations ?? []) as { quote?: string; source?: string }[]).length > 0 && (
                  <CitationChips citations={(draftSection.data!.data!.citations ?? []) as { quote?: string; source?: string }[]} />
                )}
                {runPipeline.data?.data && (
                  <div data-testid="pipeline-result" className="mt-3 space-y-2 text-xs">
                    <div className="flex items-center gap-2"><AiBadge /><span className="text-gray-400">多轮管道产物（草稿区〔R16〕——审定仍由人）</span>
                      {runPipeline.data.data.rewritten && <span className="text-amber-600">已打回修补一轮</span>}</div>
                    <div className="grid grid-cols-3 gap-2">
                      {Object.entries(runPipeline.data.data.sections).map(([k, s]) => (
                        <div key={k} className="border rounded p-2">
                          <div className="font-medium text-foreground">{s.title}</div>
                          <div className="text-muted-foreground mt-1">{s.content.slice(0, 120)}…</div>
                          <CitationChips citations={s.citations ?? []} />
                        </div>
                      ))}
                    </div>
                    <div className="border rounded p-2">
                      <div className="font-medium text-foreground mb-1">要求逐条对齐</div>
                      {runPipeline.data.data.align_matrix.map((m, i) => (
                        <div key={i} className="flex gap-2 items-start">
                          <span className={m.status === "covered" ? "text-green-600" : m.status === "partial" ? "text-amber-600" : "text-destructive"}>
                            {m.status === "covered" ? "✓" : m.status === "partial" ? "◐" : "✕"}
                          </span>
                          <span className="text-muted-foreground">{m.requirement}</span>
                        </div>
                      ))}
                    </div>
                    <div className="border rounded p-2">
                      <div className="font-medium text-foreground mb-1">废标风险清单</div>
                      {runPipeline.data.data.risk_list.map((r, i) => (
                        <div key={i} className={r.severity === "hard" ? "text-destructive" : "text-amber-600"}>· [{r.severity}] {r.item}</div>
                      ))}
                      {!runPipeline.data.data.risk_list.length && <div className="text-gray-400">未发现废标风险项</div>}
                    </div>
                  </div>
                )}
                {runDiff.data?.data && (
                  <div data-testid="semantic-diff-result" className="mt-3 rounded border p-2 text-xs space-y-1">
                    <div className="flex items-center gap-2"><span className="font-medium text-foreground">语义对比（C-R07）</span>
                      <span className="text-gray-400">+{runDiff.data.data.diff.stats.added} / -{runDiff.data.data.diff.stats.removed} / ~{runDiff.data.data.diff.stats.changed}</span></div>
                    {runDiff.data.data.impacts.map((im, i) => (
                      <div key={i} className={im.severity === "hard" ? "text-destructive" : im.severity === "soft" ? "text-amber-600" : "text-muted-foreground"}>
                        · [{im.severity}] {im.point}
                      </div>
                    ))}
                    {!runDiff.data.data.impacts.length && <div className="text-gray-400">无显著影响项</div>}
                  </div>
                )}
                {runQuoteHint.data?.data && (
                  <div data-testid="quote-hint-result" className="mt-3 rounded border border-amber-200 bg-amber-50 p-2 text-xs space-y-1">
                    {runQuoteHint.data.data.ok ? (
                      <>
                        <div className="flex items-center gap-2"><AiBadge /><span className="font-medium text-amber-800">报价测算（算术由代码做——审定由报价审定人）</span></div>
                        <div className="text-foreground">候选区间：¥{runQuoteHint.data.data.band?.[0]?.toLocaleString()} – ¥{runQuoteHint.data.data.band?.[1]?.toLocaleString()}
                          <span className="text-gray-400">（{runQuoteHint.data.data.band_basis}；样本 {runQuoteHint.data.data.stats?.history_count} 条）</span></div>
                        {runQuoteHint.data.data.suggestion && <div className="text-muted-foreground">策略建议：{runQuoteHint.data.data.suggestion}</div>}
                      </>
                    ) : (
                      <DegradedNotice reason={runQuoteHint.data.data.reason} />
                    )}
                  </div>
                )}
              </div>
              <div className="space-y-2">
                <div className="text-xs text-gray-400">{SECTION_NAMES[secType]}版本链（勾选两版对比 P29）</div>
                {versions.map((v) => (
                  <div key={v.id} className={`border rounded p-2 text-xs ${compare.some((x) => x.id === v.id) ? "border-blue-500" : ""}`}>
                    <label className="flex items-center gap-2">
                      <Input type="checkbox" checked={compare.some((x) => x.id === v.id)}
                        onChange={(e) => setCompare(e.target.checked ? [...compare, v].slice(-2) : compare.filter((x) => x.id !== v.id))} />
                      <span className="font-medium">v{v.version}</span>
                      {v.status === 1 && <span className="text-green-700">已审</span>}
                      <span className="text-gray-400">{v.creator_name} · {fmtTime(v.time)}</span>
                    </label>
                    <div className={`mt-1 text-muted-foreground ${compare.length === 2 && !compare.some((x) => x.id === v.id) ? "opacity-40" : ""}`}>{v.content.slice(0, 120)}</div>
                  </div>
                ))}
                {compare.length === 2 && (() => {
                  const [a, b] = [...compare].sort((x, y) => x.version - y.version);
                  const diff = lineDiff(a.content, b.content);
                  return (
                    <div className="text-xs border rounded p-2 space-y-1 bg-secondary">
                      <div className="text-blue-700">P29 对比：v{a.version} ↔ v{b.version}（行级差异）</div>
                      {diff.old.map((l, i) => <div key={`o${i}`} className="text-destructive bg-red-50 rounded px-1">− {l}</div>)}
                      {diff.new.map((l, i) => <div key={`n${i}`} className="text-green-700 bg-green-50 rounded px-1">+ {l}</div>)}
                      {!diff.old.length && !diff.new.length && <div className="text-gray-400">两版无行级差异</div>}
                    </div>
                  );
                })()}
              </div>
            </div>
          )}

          {tab === "quotes" && (
            <div className="space-y-3">
              {d.can_edit && (
                <div className="flex gap-2 items-center text-xs">
                  <Input className="border rounded px-2 py-1 w-40" type="number" placeholder="报价金额（元）" value={quoteDraft} onChange={(e) => setQuoteDraft(e.target.value)} />
                  <Button disabled={!(Number(quoteDraft) > 0) || act.isPending}
                    onClick={() => { act.mutate({ path: `requests/${d.id}/quotes`, body: { amount: Number(quoteDraft) } }); setQuoteDraft(""); }}
                    className="bg-primary text-white rounded px-3 py-1 disabled:opacity-50">录入报价（新版本）</Button>
                  <span className="text-gray-400">审定通过（status=2）才对销售可见〔R15〕；同步 CRM 前须有审定报价</span>
                </div>
              )}
              <Table className="w-full text-xs">
                <TableHeader className="bg-secondary text-muted-foreground"><TableRow><TableHead className="text-left px-2 py-1">版本</TableHead><TableHead className="text-left px-2 py-1">金额</TableHead><TableHead className="text-left px-2 py-1">状态</TableHead><TableHead className="text-left px-2 py-1">录入人</TableHead><TableHead className="text-left px-2 py-1">审定人</TableHead><TableHead className="text-left px-2 py-1">操作（P30 人工把关）</TableHead></TableRow></TableHeader>
                <TableBody>
                  {(d.quotes ?? []).map((q) => (
                    <TableRow key={q.id} className="border-t">
                      <TableCell className="px-2 py-1.5">v{q.version}</TableCell>
                      <TableCell className="px-2 py-1.5">{q.amount.toLocaleString()} 元</TableCell>
                      <TableCell className="px-2 py-1.5">{q.status === 3 ? <span className="text-emerald-700">已同步</span> : q.status === 2 ? <span className="text-green-700">已审定</span> : q.status === 1 ? <span className="text-amber-600">待审定</span> : "草稿"}</TableCell>
                      <TableCell className="px-2 py-1.5 text-muted-foreground">{q.creator_name ?? "-"}</TableCell>
                      <TableCell className="px-2 py-1.5 text-muted-foreground">{q.reviewer_name ?? "-"}</TableCell>
                      <TableCell className="px-2 py-1.5 space-x-2">
                        {q.status === 0 && d.can_edit && <Button variant="link" onClick={() => act.mutate({ path: `quotes/${q.id}/submit` })}>提交审定</Button>}
                        {q.status === 1 && d.can_head && <Button className="text-green-700 hover:underline" onClick={() => act.mutate({ path: `quotes/${q.id}/review`, body: { decision: "approve" } })}>审定通过</Button>}
                        {q.status === 1 && d.can_head && <Button className="text-destructive hover:underline" onClick={() => { const r = prompt("打回理由："); if (r != null) act.mutate({ path: `quotes/${q.id}/review`, body: { decision: "reject", reason: r } }); }}>打回</Button>}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <div className="text-[10px] text-gray-400">报价审定属 global_forbidden（〔R16〕人工把关点）——本页无 AI 写入报价路径</div>
            </div>
          )}

          {tab === "parse" && (
            <div className="text-xs space-y-3">
              <div className="flex gap-2 items-center flex-wrap">
                <label className="border rounded px-2 py-1 cursor-pointer hover:bg-secondary bg-background">
                  ⬆ 上传招标文件（PDF/Word/Excel/扫描件/图片，≤200MB）
                  <Input type="file" className="hidden" accept=".pdf,.docx,.xlsx,.doc,.xls,.txt,.md,.zip,.png,.jpg,.jpeg"
                    onChange={(e) => { const f = e.target.files?.[0]; if (f) void uploadTender(f); e.target.value = ""; }} />
                </label>
                <span className="text-gray-400">上传即登记并自动解析（file-worker 隔离队列；扫描件走 OCR，置信低转人工）</span>
              </div>
              {(d.docs ?? []).map((doc) => {
                const ps = PARSE_ST[doc.parse_status] ?? ["?", ""];
                return (
                  <div key={doc.id} className="border rounded p-2 space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{doc.file_name}</span>
                      <span className={ps[1]}>{ps[0]}</span>
                      {(doc.parse_status === 3 || doc.parse_status === 4) && d.can_edit && (
                        <>
                          <Button variant="link" onClick={() => rawAct.mutate({ path: `/bid/docs/${doc.id}/reparse`, method: "POST" })}>重新解析</Button>
                          <Button className="text-amber-600 hover:underline" onClick={() => { setManualOpen(true); setManual({ project_name: "", deadline: "", earnest_money: "", quals: "", scores: "", note: "" }); }}>人工补录确认</Button>
                        </>
                      )}
                    </div>
                    {doc.parse_status === 1 && <div className="text-gray-400">解析中（抽取五要素：项目/截止/资质/评分点/保证金）…</div>}
                  </div>
                );
              })}
              {d.tender_extract ? (
                <div className="space-y-1">
                  <div className="text-muted-foreground">抽取结果{d.parse_low_confidence ? <span className="text-amber-600">（低置信——请人工确认后清除标记）</span> : ""}</div>
                  <pre className="bg-secondary rounded p-3 whitespace-pre-wrap overflow-auto max-h-56">{JSON.stringify(d.tender_extract, null, 2)}</pre>
                  <TenderLayout extract={d.tender_extract} />
                  {d.parse_low_confidence && d.can_edit && (
                    <Button className="text-amber-700 border border-amber-300 rounded px-2 py-1 hover:bg-amber-50" onClick={() => setManualOpen(true)}>人工确认/修正（清除低置信标记）</Button>
                  )}
                </div>
              ) : (
                <div className="text-gray-400">尚未解析——上传招标文件后自动抽取（项目/截止时间/资质/评分点/保证金，逐字段原文回指）</div>
              )}
            </div>
          )}

          {tab === "comments" && (
            <div className="space-y-2 text-xs">
              <div className="flex gap-2">
                <Input className="border rounded px-2 py-1 flex-1" placeholder="对分册/标书写评论…" value={comment} onChange={(e) => setComment(e.target.value)} />
                <Button className="bg-primary text-white rounded px-3 py-1 disabled:opacity-50" disabled={!comment.trim() || act.isPending}
                  onClick={() => { act.mutate({ path: `requests/${d.id}/comments`, body: { content: comment } }); setComment(""); }}>发布</Button>
              </div>
              {(comments.data?.data ?? []).map((c) => (
                <div key={c.id} className="border rounded p-2">
                  <span className="font-medium">{c.creator_name}</span>
                  <span className="text-gray-400 ml-2">{fmtTime(c.time)}</span>
                  <div className="text-muted-foreground mt-0.5">{c.content}</div>
                </div>
              ))}
              {!comments.data?.data?.length && <div className="text-gray-400">暂无评论（PRD 5.10 规则 5：版本快照 + 权限内编辑 + 评论）</div>}
            </div>
          )}

          {tab === "report" && d.opp_id && (
            <div className="text-xs space-y-3">
              <div className="flex gap-2 items-center">
                <NativeSelect className="border rounded px-2 py-1" value={reportType} onChange={(e) => setReportType(Number(e.target.value))}>
                  <option value={1}>中标分析</option>
                  <option value={2}>失标分析</option>
                </NativeSelect>
                <Button className="border rounded px-2 py-1 hover:bg-secondary disabled:opacity-50" disabled={draftReport.isPending}
                  onClick={() => draftReport.mutate()}>AI 起草报告{draftReport.isPending ? "…" : ""}</Button>
                <span className="text-gray-400">草稿（status=0）须人工确认归档——归档后才可置中标/失标终态</span>
              </div>
              {(reports.data ?? []).map((r) => (
                <div key={r.id} className="border rounded p-3 space-y-2">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{r.type === 1 ? "中标分析报告" : "失标分析报告"}</span>
                    <span className={`rounded px-1.5 py-0.5 ${r.status === 2 ? "bg-green-100 text-green-700" : "bg-secondary text-muted-foreground"}`}>
                      {r.status === 2 ? "已归档" : "草稿（AI 起草）"}</span>
                    {r.status !== 2 && (
                      <Button className="text-green-700 hover:underline" disabled={rawAct.isPending}
                        onClick={() => rawAct.mutate({ path: `/opportunities/${d.opp_id}/reports/${r.id}/archive`, method: "POST", body: {} })}>确认归档</Button>
                    )}
                  </div>
                  {Object.entries(r.sections ?? {}).map(([k, v]) => (
                    <div key={k}><span className="text-gray-400">{k}：</span>{String(v ?? "")}</div>
                  ))}
                </div>
              ))}
              {!reports.data?.length && <div className="text-gray-400">该商机暂无分析报告（开标后回填结果 → AI 起草 → 人工归档 → 置终态）</div>}
            </div>
          )}

          {manualOpen && (
            <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={() => setManualOpen(false)}>
              <div className="bg-background rounded-lg p-4 w-[560px] space-y-2 text-sm" onClick={(e) => e.stopPropagation()}>
                <div className="font-medium">人工兜底确认（P26 验收：OCR 置信低 → 人工补录）</div>
                <Input className="border rounded px-2 py-1.5 w-full" placeholder="项目名称" value={manual.project_name} onChange={(e) => setManual({ ...manual, project_name: e.target.value })} />
                <Input className="border rounded px-2 py-1.5 w-full" type="datetime-local" value={manual.deadline} onChange={(e) => setManual({ ...manual, deadline: e.target.value })} />
                <Input className="border rounded px-2 py-1.5 w-full" type="number" placeholder="保证金（元）" value={manual.earnest_money} onChange={(e) => setManual({ ...manual, earnest_money: e.target.value })} />
                <Textarea className="border rounded px-2 py-1.5 w-full h-16" placeholder="资质要求（每行一条）" value={manual.quals} onChange={(e) => setManual({ ...manual, quals: e.target.value })} />
                <Textarea className="border rounded px-2 py-1.5 w-full h-16" placeholder="评分点（每行一条）" value={manual.scores} onChange={(e) => setManual({ ...manual, scores: e.target.value })} />
                <Input className="border rounded px-2 py-1.5 w-full" placeholder="备注" value={manual.note} onChange={(e) => setManual({ ...manual, note: e.target.value })} />
                <div className="flex justify-end gap-2">
                  <Button className="border rounded px-3 py-1.5" onClick={() => setManualOpen(false)}>取消</Button>
                  <Button className="bg-primary text-white rounded px-3 py-1.5 disabled:opacity-50" disabled={act.isPending} onClick={confirmManual}>确认（清除低置信标记，回填商机预计投标时间）</Button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
