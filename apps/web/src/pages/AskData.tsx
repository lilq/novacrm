/** P36 AI 问数（I7）：自然语言查数据——只读、只出表格与口径说明。
 *
 * 每次问答：生成 SQL → 安全校验（只读安全视图/函数白名单/强制 LIMIT）→ 只读事务执行 → 原始与改写 SQL 均进审计。
 * 无把握时明确回答「数据不足」，不编数。 */
import { Button, Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { Badge, BTN, CARD, INPUT, Notice, PageHead, TD, TH, errMsg, money, useMsg, type Tone } from "./i7ui";
import { AiBadge, LineageData, MetricLineage, SourcePanel } from "./aiui";

interface AskResult {
  run_id: string;
  status: "ok" | "insufficient" | "rejected" | "failed";
  note: string | null;
  question: string;
  sql_original: string | null;
  sql: string | null;
  source: { views: string[]; filters: string };
  latency_ms: number;
  columns?: string[];  // 问数接口返回的是列名数组（与报表页的 [字段, 中文名] 不同）
  rows?: Record<string, unknown>[];
  row_count?: number;
  truncated?: boolean;
  limit?: number;
  reason?: string | null;
  suggest_reports?: boolean;
  hint?: string;
  // C-R06 审计三件（SMQ + 编译/改写 SQL + guard 判定）与 EXPLAIN 预检
  smq_raw?: string | null;
  guard?: { verdict: string; reason: string | null };
  explain?: { est_rows?: number; total_cost?: number };
  // V3-P1-5：命中的语义层口径（只读；点击看血缘）
  semantic_metrics?: { id: string; name: string; view: string; column: string;
    description?: string; unit?: string | null; formula_sql?: string | null;
    synonyms?: string[]; match_score?: number }[];
}
interface History { question: string; sql: string | null; status: string; row_count: number | null; time: string }

const STAGE: Record<string, string> = { valid: "有效项目", bidding: "投标中", opened: "已开标", won: "中标", lost: "失标", closed: "合同签订" };

const STATUS: Record<string, [string, Tone]> = {
  ok: ["已出数", "green"], insufficient: ["数据不足", "amber"], rejected: ["未生成可执行的查询", "red"], failed: ["执行失败", "red"],
};

export default function AskData() {
  const qc = useQueryClient();
  const m = useMsg();
  const [q, setQ] = useState("");
  const [showSql, setShowSql] = useState(false);
  const [lineage, setLineage] = useState<LineageData | null>(null);
  const loadLineage = async (metricId: string) => {
    try {
      const r = await api.get<LineageData>(`/ai/semantic/lineage?metric_id=${metricId}`);
      setLineage(r.data);
    } catch { setLineage(null); }
  };

  const history = useQuery({ queryKey: ["ask-history"], queryFn: () => api.get<History[]>("/ai/ask-data/history"), retry: false });
  const ask = useMutation({
    mutationFn: (question: string) => api.post<AskResult>("/ai/ask-data", { question }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["ask-history"] }),
  });
  const d = ask.data?.data;
  const sourceRows = d ? [
    { label: "SMQ 语义查询（模型输出）", value: d.smq_raw ?? "（SMQ 路径未命中——直出 SQL 回退）" },
    { label: "编译/改写后 SQL（guard 通过）", value: d.sql ?? "—", ok: d.status === "ok" },
    { label: "guard 判定", value: d.guard ? `${d.guard.verdict}${d.guard.reason ? "：" + d.guard.reason : ""}` : "—", ok: d.guard?.verdict === "pass" },
    { label: "EXPLAIN 预检", value: d.explain?.est_rows != null ? `估算 ${d.explain.est_rows} 行 / 成本 ${d.explain.total_cost ?? "-"}` : "—", ok: true },
    { label: "数据范围", value: d.source?.filters ?? "租户内 · 只读安全视图", ok: true },
  ] : [];

  const cell = (col: string, v: unknown) => {
    if (v === null || v === undefined) return "-";
    if (col === "stage_code") return STAGE[String(v)] ?? String(v);  // 阶段码给中文；同一行的其它列保留原值
    if (typeof v === "number") return /amount|money|planned|actual/i.test(col) ? money(v) : String(v);
    if (typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v) && !/^\d{4}-\d{2}/.test(v)) return /amount|money|planned|actual/i.test(col) ? money(v) : v;
    return String(v);
  };

  return (
    <div className="space-y-4">
      <PageHead page="P36" title="AI 问数" desc="只读：只查租户内、你数据范围内的只读安全视图，单次最多 1000 行；未审定的报价不在可查范围。提问示例：本月各阶段的商机有多少？"
        right={<Link to="/reports" className="text-sm text-primary underline">内置报表</Link>} />
      <div className={`${CARD} p-3 flex gap-2 text-sm`}>
        <Input className={`${INPUT} flex-1`} placeholder="用一句话描述你想看的数据（≥4 个字）" value={q} maxLength={500}
          onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && q.trim().length >= 4 && !ask.isPending) ask.mutate(q.trim()); }} />
        <Button className={BTN} disabled={q.trim().length < 4 || ask.isPending} onClick={() => ask.mutate(q.trim())}>{ask.isPending ? "查询中…" : "提问"}</Button>
      </div>
      <Notice msg={m.msg} />
      {ask.isError && <Notice msg={{ kind: "err", text: errMsg(ask.error, "问数失败") }} />}
      {d && (
        <div className={`${CARD} overflow-hidden`}>
          <div className="flex items-center justify-between px-4 py-3 border-b text-sm">
            <div className="flex items-center gap-2">
              <Badge tone={STATUS[d.status]?.[1] ?? "gray"}>{STATUS[d.status]?.[0] ?? d.status}</Badge>
              <AiBadge /> {/* C-R10：AI 生成内容显式标识（不可自助关闭） */}
              <span className="text-muted-foreground">{d.question}</span>
              <span className="text-xs text-gray-400">{d.latency_ms} ms</span>
            </div>
            <Button className={BTN} onClick={() => setShowSql(!showSql)}>{showSql ? "收起 SQL" : "查看 SQL"}</Button>
          </div>
          {d.status === "ok" && d.columns && (
            <>
              <div className="overflow-auto">
                <Table className="w-full text-sm">
                  <TableHeader className="bg-secondary text-muted-foreground"><TableRow>{d.columns.map((c) => <TableHead key={c} className={TH}>{c}</TableHead>)}</TableRow></TableHeader>
                  <TableBody>
                    {(d.rows ?? []).map((row, i) => (
                      <TableRow key={i} className="border-t">{d.columns!.map((c) => <TableCell key={c} className={TD}>{cell(c, row[c])}</TableCell>)}</TableRow>
                    ))}
                  </TableBody>
                </Table>
                {!d.rows?.length && <div className="p-8 text-sm text-gray-400 text-center">查询结果为空</div>}
              </div>
              <div className="px-4 py-2 text-xs text-muted-foreground border-t bg-secondary">
                共 {d.row_count} 行{d.truncated ? `（已达 ${d.limit} 行上限，结果被截断，请收窄条件）` : ""} · 口径：{d.source.filters} · 数据源：{d.source.views.join("、") || "-"}
                <SourcePanel rows={sourceRows} /> {/* C-R06 审计三件 + EXPLAIN 预检 */}
              </div>
            </>
          )}
          {(d.semantic_metrics?.length ?? 0) > 0 && (
            <div className="px-4 py-2 text-xs border-t bg-indigo-50/30">
              <div className="text-muted-foreground mb-1">命中口径（点击看血缘）：</div>
              <div className="flex flex-wrap gap-2">
                {d.semantic_metrics!.map((sm) => (
                  <Button key={sm.id} onClick={() => void loadLineage(sm.id)}
                    className="rounded border border-indigo-200 bg-background px-2 py-0.5 text-indigo-700 hover:bg-indigo-50">
                    {sm.name}（{sm.view}.{sm.column}）
                  </Button>
                ))}
              </div>
              {lineage && <div className="mt-2"><MetricLineage data={lineage} /></div>}
            </div>
          )}
          {d.status !== "ok" && (
            <div className="p-4 text-sm space-y-2">
              <div>{d.note ?? d.reason ?? "未能出数"}</div>
              {d.suggest_reports && <div className="text-muted-foreground">{d.hint} <Link to="/reports" className="text-primary underline">前往报表中心</Link></div>}
            </div>
          )}
          {showSql && (
            <div className="px-4 py-3 text-xs font-mono bg-sidebar text-sidebar-foreground space-y-2 overflow-auto">
              {d.sql_original && d.sql_original !== d.sql && (<div><div className="text-gray-400">模型生成（原始）</div><pre className="whitespace-pre-wrap">{d.sql_original}</pre></div>)}
              <div><div className="text-gray-400">实际执行（安全层改写后：强制 LIMIT {d.limit ?? 1000}）</div><pre className="whitespace-pre-wrap">{d.sql ?? "（未生成）"}</pre></div>
            </div>
          )}
        </div>
      )}

      <div className={`${CARD} overflow-hidden`}>
        <div className="px-4 py-3 text-sm font-medium border-b">我的问答历史（最近 50 条）</div>
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground"><TableRow><TableHead className={TH}>时间</TableHead><TableHead className={TH}>问题</TableHead><TableHead className={TH}>结果</TableHead><TableHead className={TH}>行数</TableHead></TableRow></TableHeader>
          <TableBody>
            {(history.data?.data ?? []).map((h, i) => (
              <TableRow key={i} className="border-t">
                <TableCell className={`${TD} text-muted-foreground`}>{fmtTime(h.time)}</TableCell>
                <TableCell className={`${TD} max-w-md truncate`} title={h.question ?? ""}>{h.question ?? "-"}</TableCell>
                <TableCell className={TD}><Badge tone={STATUS[h.status]?.[1] ?? "gray"}>{STATUS[h.status]?.[0] ?? h.status}</Badge></TableCell>
                <TableCell className={`${TD} text-muted-foreground`}>{h.row_count ?? "-"}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {history.isSuccess && !history.data.data.length && <div className="p-6 text-sm text-gray-400 text-center">还没有提问记录</div>}
      </div>
    </div>
  );
}
