/** 采集管道(P68 采集源 / P69 抓取日志 / P70 复核队列,三 Tab——与 P32/P18 合并入口同模式)。
 *  服务端 /ai/collection/*(C-R09):confidence 由代码计算,<80 进复核;来源建表上限 5/行业包 10;
 *  采纳进库 / 拒绝带理由。污点(taint)条目降级进入待审区(KB §3.3)。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow, Textarea } from "@/components/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";
import { Badge, BTN, BTN_PLAIN, CARD, INPUT, Notice, PageHead, TD, TH, WideModal, useMsg } from "./i7ui";

interface SourceRow { id: string; name: string; kind: string; scope_key: string; status: number; max_sources: number | null; time: string }
interface FetchLogRow { id: string; source: string; trigger: string; status: string; items_new: number; items_review: number; error: string | null; started_at: string }
interface ReviewRow { id: string; title: string; confidence: number | null; source_url: string | null; taint: number; source_name: string; time: string }

const KIND: Record<string, string> = { manual: "手动粘贴", mcp: "MCP 连接器", http_import: "HTTP 导入", rss_import: "RSS 订阅" };
const SCOPE: Record<string, string> = { competitor: "竞对情报", policy: "政策", tender_notice: "招标公告" };
const FSTATUS: Record<string, [string, "green" | "red"]> = { ok: ["成功", "green"], failed: ["失败", "red"] };

export default function Collection() {
  const qc = useQueryClient();
  const m = useMsg();
  const [tab, setTab] = useState<"sources" | "logs" | "review">("sources");
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ name: "", kind: "manual", endpoint_url: "", scope_key: "competitor" });
  const [sourceId, setSourceId] = useState("");
  const [paste, setPaste] = useState("");
  const [reviewReason, setReviewReason] = useState<Record<string, string>>({});

  const sources = useQuery({ queryKey: ["col-sources"], queryFn: () => api.get<SourceRow[]>("/ai/collection/sources") });
  const logs = useQuery({ queryKey: ["col-logs"], queryFn: () => api.get<FetchLogRow[]>("/ai/collection/fetch-logs"), enabled: tab === "logs" });
  const review = useQuery({ queryKey: ["col-review"], queryFn: () => api.get<ReviewRow[]>("/ai/collection/review-queue"), enabled: tab === "review" });

  const create = useMutation({
    mutationFn: () => api.post("/ai/collection/sources", {
      name: form.name.trim(), kind: form.kind,
      endpoint_url: form.endpoint_url.trim() || undefined, scope_key: form.scope_key,
    }),
    onSuccess: () => { m.ok("采集源已创建"); setShowNew(false); setForm({ name: "", kind: "manual", endpoint_url: "", scope_key: "competitor" }); void qc.invalidateQueries({ queryKey: ["col-sources"] }); },
    onError: (e) => m.err(e, "创建失败(仅租户管理员)"),
  });
  const fetchNow = useMutation({
    mutationFn: () => {
      const src = (sources.data?.data ?? []).find((s) => s.id === sourceId);
      if (!src) throw new ApiError("COMMON.INVALID", 422, undefined, "请先选择采集源");
      if (src.kind === "rss_import") {  // P1-2:RSS 源直接从订阅地址拉取(无需粘贴)
        return api.post("/ai/collection/fetch-rss", { source_id: Number(src.id), trigger: "manual" });
      }
      const items = paste.trim().split("\n").filter(Boolean).slice(0, 50).map((line) => {
        const c = line.split("|").map((s) => s.trim());
        return { title: c[0] ?? "", content: c[1] ?? "", source_url: c[2] || undefined };
      }).filter((i) => i.title);
      if (!items.length) throw new ApiError("COMMON.INVALID", 422, undefined, "没有可抓取的条目(格式:标题 | 内容 | URL)");
      return api.post("/ai/collection/fetch", { source_id: Number(src.id), items, trigger: "manual" });
    },
    onSuccess: () => { m.ok("抓取完成:新条目进库,低置信(confidence<80)自动进复核队列;注入初筛命中条目污点标记(taint=3)"); setPaste(""); void qc.invalidateQueries({ queryKey: ["col-logs"] }); void qc.invalidateQueries({ queryKey: ["col-review"] }); },
    onError: (e) => m.err(e, "抓取失败"),
  });
  const reviewMut = useMutation({
    mutationFn: (vars: { item_id: string; approve: boolean; reason: string | null }) =>
      api.post("/ai/collection/review", { item_id: Number(vars.item_id), approve: vars.approve, reason: vars.reason }),
    onSuccess: (_d, vars) => { m.ok(vars.approve ? "已采纳入库" : "已拒绝"); void qc.invalidateQueries({ queryKey: ["col-review"] }); },
    onError: (e) => m.err(e, "复核失败"),
  });
  const selectedKind = (sources.data?.data ?? []).find((s) => s.id === sourceId)?.kind ?? "";

  return (
    <div className="space-y-4">
      <PageHead page="P68" title="采集管道" desc="外部来源(公告/政策/MCP)→ confidence 代码计算 → 低于 80 进复核队列(maker-checker)→ 采纳入库(竞对情报空间入库即 proposed);污点条目降级。" />
      <div className="flex gap-2">
        {([["sources", "采集源 P68"], ["logs", "抓取日志 P69"], ["review", "复核队列 P70"]] as const).map(([k, label]) => (
          <Button key={k} onClick={() => setTab(k)} className={`px-3 py-1.5 text-sm rounded ${tab === k ? "bg-primary text-white" : "bg-background border"}`}>{label}</Button>
        ))}
        {tab === "sources" && <Button className={`${BTN} ml-auto`} onClick={() => setShowNew(true)}>+ 新建采集源</Button>}
      </div>
      <Notice msg={m.msg} />

      {tab === "sources" && (
        <div className={`${CARD} overflow-hidden`}>
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow><TableHead className={TH}>名称</TableHead><TableHead className={TH}>类型</TableHead><TableHead className={TH}>入库空间</TableHead><TableHead className={TH}>状态</TableHead><TableHead className={TH}>上限</TableHead><TableHead className={TH}>创建</TableHead></TableRow>
            </TableHeader>
            <TableBody>
              {(sources.data?.data ?? []).map((s) => (
                <TableRow key={s.id} className="border-t">
                  <TableCell className={`${TD} font-medium`}>{s.name}</TableCell>
                  <TableCell className={TD}>{KIND[s.kind] ?? s.kind}</TableCell>
                  <TableCell className={TD}>{SCOPE[s.scope_key] ?? s.scope_key}</TableCell>
                  <TableCell className={TD}><Badge tone={s.status === 1 ? "green" : "gray"}>{s.status === 1 ? "启用" : "停用"}</Badge></TableCell>
                  <TableCell className={TD}>{s.max_sources ?? 5}</TableCell>
                  <TableCell className={`${TD} text-muted-foreground`}>{fmtTime(s.time)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {sources.isSuccess && !sources.data.data.length && <div className="p-8 text-sm text-gray-400 text-center">暂无采集源</div>}
        </div>
      )}

      {tab === "logs" && (
        <>
          <div className={`${CARD} p-3 space-y-2 text-sm`}>
            <div className="flex gap-2 items-center">
              <NativeSelect className={`${INPUT} w-56`} value={sourceId} onChange={(e) => setSourceId(e.target.value)}>
                <option value="">选择采集源 *</option>
                {(sources.data?.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </NativeSelect>
              <Button className={BTN} disabled={!sourceId || fetchNow.isPending} onClick={() => fetchNow.mutate()}>
                {fetchNow.isPending ? "抓取中…" : selectedKind === "rss_import" ? "拉取 RSS" : "手动抓取"}
              </Button>
              <span className="text-xs text-gray-400">{selectedKind === "rss_import"
                ? "RSS 源点击「拉取 RSS」即从订阅地址抓取(每日 08:30 亦自动拉取);新源域名须在 egress 白名单登记。"
                : "MCP 连接器来源由调度扫描;粘贴形态每行「标题 | 内容 | URL」,≤50 条。"}</span>
            </div>
            {selectedKind !== "rss_import" && <Textarea className={`${INPUT} w-full h-24 font-mono text-xs`} placeholder={"竞对中标某幕墙工程公告 | 全文内容… | https://example.com/ggzy/1"} value={paste} onChange={(e) => setPaste(e.target.value)} />}
          </div>
          <div className={`${CARD} overflow-hidden`}>
            <Table className="w-full text-sm">
              <TableHeader className="bg-secondary text-muted-foreground">
                <TableRow><TableHead className={TH}>来源</TableHead><TableHead className={TH}>触发</TableHead><TableHead className={TH}>状态</TableHead><TableHead className={TH}>新增</TableHead><TableHead className={TH}>进复核</TableHead><TableHead className={TH}>开始时间</TableHead><TableHead className={TH}>错误</TableHead></TableRow>
              </TableHeader>
              <TableBody>
                {(logs.data?.data ?? []).map((l) => (
                  <TableRow key={l.id} className="border-t">
                    <TableCell className={`${TD} font-medium`}>{l.source}</TableCell>
                    <TableCell className={TD}>{l.trigger}</TableCell>
                    <TableCell className={TD}><Badge tone={FSTATUS[l.status]?.[1] ?? "gray"}>{FSTATUS[l.status]?.[0] ?? l.status}</Badge></TableCell>
                    <TableCell className={TD}>{l.items_new}</TableCell>
                    <TableCell className={TD}>{l.items_review}</TableCell>
                    <TableCell className={`${TD} text-muted-foreground`}>{fmtTime(l.started_at)}</TableCell>
                    <TableCell className={`${TD} text-destructive`}>{l.error ?? "-"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {logs.isSuccess && !logs.data.data.length && <div className="p-8 text-sm text-gray-400 text-center">暂无抓取日志</div>}
          </div>
        </>
      )}

      {tab === "review" && (
        <div className={`${CARD} overflow-hidden`}>
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow><TableHead className={TH}>条目</TableHead><TableHead className={TH}>置信</TableHead><TableHead className={TH}>污点</TableHead><TableHead className={TH}>来源</TableHead><TableHead className={TH}>时间</TableHead><TableHead className={TH}>拒绝理由(可选)与操作</TableHead></TableRow>
            </TableHeader>
            <TableBody>
              {(review.data?.data ?? []).map((r) => (
                <TableRow key={r.id} className="border-t">
                  <TableCell className={`${TD} font-medium`}>
                    {r.title}
                    {r.source_url && <a href={r.source_url} target="_blank" rel="noreferrer" className="text-xs text-primary underline ml-1">来源 ↗</a>}
                  </TableCell>
                  <TableCell className={TD}><Badge tone={(r.confidence ?? 0) < 50 ? "red" : "amber"}>{r.confidence != null ? r.confidence.toFixed(0) : "-"}</Badge></TableCell>
                  <TableCell className={TD}>{r.taint >= 3 ? <Badge tone="red">注入嫌疑({r.taint})</Badge> : r.taint > 0 ? <Badge tone="amber">污染 {r.taint}</Badge> : "-"}</TableCell>
                  <TableCell className={TD}>{r.source_name}</TableCell>
                  <TableCell className={`${TD} text-muted-foreground`}>{fmtTime(r.time)}</TableCell>
                  <TableCell className={TD}>
                    <div className="flex gap-2 items-center">
                      <Input className={`${INPUT} w-40`} placeholder="拒绝理由" value={reviewReason[r.id] ?? ""} onChange={(e) => setReviewReason({ ...reviewReason, [r.id]: e.target.value })} />
                      <Button className={BTN_PLAIN} onClick={() => reviewMut.mutate({ item_id: r.id, approve: false, reason: reviewReason[r.id] || null })}>拒绝</Button>
                      <Button className={BTN} onClick={() => reviewMut.mutate({ item_id: r.id, approve: true, reason: null })}>采纳入库</Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {review.isSuccess && !review.data.data.length && <div className="p-8 text-sm text-gray-400 text-center">复核队列为空(confidence 低于 80 的条目才会进入)</div>}
        </div>
      )}

      {showNew && (
        <WideModal title="新建采集源" onClose={() => setShowNew(false)}>
          <Notice msg={m.msg} />
          <Input className={`${INPUT} w-full`} placeholder="名称(如:幕墙行业招标公告)" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <NativeSelect className={`${INPUT} w-full`} value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
            {Object.entries(KIND).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </NativeSelect>
          {form.kind !== "manual" && <Input className={`${INPUT} w-full`} placeholder={form.kind === "rss_import" ? "RSS 订阅地址(http/https,出网须在 egress 白名单登记)" : "端点 URL(mcp/http_import 必填)"} value={form.endpoint_url} onChange={(e) => setForm({ ...form, endpoint_url: e.target.value })} />}
          <NativeSelect className={`${INPUT} w-full`} value={form.scope_key} onChange={(e) => setForm({ ...form, scope_key: e.target.value })}>
            {Object.entries(SCOPE).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </NativeSelect>
          <div className="text-xs text-muted-foreground">建表上限:默认 5、行业包 10(collection_source 建表上限约束);仅租户管理员可创建。</div>
          <div className="flex justify-end gap-2">
            <Button className={BTN_PLAIN} onClick={() => setShowNew(false)}>取消</Button>
            <Button className={BTN} disabled={form.name.trim().length < 2 || create.isPending} onClick={() => create.mutate()}>创建</Button>
          </div>
        </WideModal>
      )}
    </div>
  );
}
