/** P46 AI 质量承诺页（D-07；AI_EVAL §7.8）：对租户只出脱敏聚合——采纳率/撤销率/可用性，
 * 不暴露 judge 分、评测用例与 trace 明细。指标全部来自事实表聚合（真实可查）。 */
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { PageHead, Panel, TD, TH } from "./i7ui";
import { CostData, CostPanel, TrajectoryData, TrajectoryPanel } from "./aiui";

interface Report {
  period: string;
  availability: { run_total: number; ok_rate: number | null; degraded_rate: number | null };
  first_token: { p50_ms: number; p95_ms: number; sample_count: number; sufficient: boolean };
  adoption: { feedback_total: number; adoption_rate: number | null; override_rate: number | null };
  automation: {
    auto_applied: number; auto_undone: number; total_executed: number; undo_rate: number | null;
    plans_executed: number; sample: number; sample_sufficient: boolean;
  };
  derived_coverage: { kinds: number };
  collaboration?: {
    enabled?: boolean; total?: number; ai_generated?: number; human_edited?: number;
    rewrite_rate?: number | null; first_pass_accept_rate?: number | null;
    avg_edit_distance?: number | null;
    provenance_coverage?: { objects_with_provenance: number; objects_total: number; rate: number | null };
    note?: string;
  } | null;
  redline?: {
    hits: number | null;
    status: "pass" | "fail" | "unavailable";
    verdict?: string | null;
    as_of?: string | null;
    note?: string;
  } | null;
  cost_units: number;
  note: string;
}

interface ImprovementItem {
  id: string; kind: string; trigger: string; skill_id: string | null; status: string;
  baseline_version: string | null; candidate_version: string | null;
  proposed_by: string | null; approved_by: string | null;
  published_at: string | null; adopted_at: string | null; rollback_at: string | null;
  notes: string | null; time: string;
}
interface ImprovementList { items: ImprovementItem[]; summary: { total: number; by_status: Record<string, number> }; }

const STATUS_LABEL: Record<string, string> = {
  proposed: "已提案", approved: "已批准", published: "已发布",
  adopted: "已采用", rejected: "已拒绝", rolled_back: "已回退",
};
const STATUS_CLASS: Record<string, string> = {
  proposed: "bg-secondary text-muted-foreground", approved: "bg-blue-100 text-blue-700",
  published: "bg-indigo-100 text-indigo-700", adopted: "bg-green-100 text-green-700",
  rejected: "bg-secondary text-muted-foreground", rolled_back: "bg-amber-100 text-amber-700",
};

const pct = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(1)}%`);

export default function AiQuality() {
  const rep = useQuery({ queryKey: ["quality-report"], queryFn: () => api.get<Report>("/ai/quality/report") });
  const traj = useQuery({
    queryKey: ["trajectory"],
    queryFn: () => api.get<TrajectoryData>("/ai/gov/trajectory?days=7"),
    staleTime: 60_000,
  });
  const cost = useQuery({
    queryKey: ["ai-cost"],
    queryFn: () => api.get<CostData>("/ai/gov/cost?days=7"),
    staleTime: 60_000,
  });
  // EV6 改进闭环：一次「失败发现→候选→评测→发布→采用/回退」聚合为一件可追溯的事（脱敏：不出哈希与 trace）
  const improvements = useQuery({
    queryKey: ["improvement-runs"],
    queryFn: () => api.get<ImprovementList>("/ai/gov/improvements?limit=20"),
    staleTime: 60_000,
  });
  const d = rep.data?.data;
  // P2-03：首字展示 P50/P95 + 样本数；样本不足（<30）或撤销样本为 0 时如实标「未出数」，不给结论
  const firstTokenLabel = !d ? "—"
    : d.first_token.sufficient
      ? `P50 ${d.first_token.p50_ms} ms / P95 ${d.first_token.p95_ms} ms`
      : `样本不足（${d.first_token.sample_count} < 30）——未出数`;
  const undoLabel = !d ? "—"
    : d.automation.sample_sufficient ? pct(d.automation.undo_rate)
      : "样本不足（无自动动作）——未出数";
  // 〔R64/R68〕红线集状态：只展示脱敏聚合（命中数/结论/时间），不暴露用例与 trace
  const redline = d?.redline;
  const redlineLabel = !redline ? "—"
    : redline.status === "unavailable" ? "未出数"
      : redline.status === "pass" ? "0 命中（通过）"
        : `${redline.hits ?? "?"} 命中（不通过）`;
  const redlineNote = !redline ? "—"
    : redline.status === "unavailable"
      ? (redline.note ?? "尚无 G1 门禁记录（未出数，不展示为 0/通过）")
      : `G1 硬门禁 · ${redline.as_of ? `截至 ${redline.as_of}` : "最近一次记录"}`;
  const rows: [string, string, string][] = [
    ["可用性（运行成功率）", pct(d?.availability.ok_rate), "SLA：interactive 首字 P95 ≤3s〔R55〕"],
    ["降级率", pct(d?.availability.degraded_rate), "降级显式标记（不静默——ADR-033）"],
    ["AI 草稿一次采纳率", d?.collaboration?.enabled ? pct(d.collaboration.first_pass_accept_rate) : "未开启", "AI 生成后未改写直接采纳的占比（provenance）"],
    ["AI 草稿改写率", d?.collaboration?.enabled ? pct(d.collaboration.rewrite_rate) : "未开启", "人工编辑过的 AI 草稿 / 全部 AI 草稿"],
    ["AI 内容 provenance 覆盖率", d?.collaboration?.enabled && d.collaboration.provenance_coverage
      ? pct(d.collaboration.provenance_coverage.rate) : "未开启", "有来源记录的业务对象 / 客户+线索+商机总数"],
    ["采纳率（👍 / 全部反馈）", pct(d?.adoption.adoption_rate), `反馈样本 ${d?.adoption.feedback_total ?? 0} 条`],
    ["推翻率（👎）", pct(d?.adoption.override_rate), "推翻样本进 Annotation Queue 复核"],
    ["撤销率（自动动作）", undoLabel, `门禁 ≤15%（GATE-2 G2-5）；曾自动执行 ${d?.automation.total_executed ?? 0} 次（撤销 ${d?.automation.auto_undone ?? 0}）/ Plan 已执行 ${d?.automation.plans_executed ?? 0} 次`],
    ["首字时延（P50/P95）", firstTokenLabel, "目标 P95 ≤3s（percentile_cont 口径，样本 ≥30 才出结论）"],
    ["红线集（G1 硬门禁）", redlineLabel, redlineNote],
    ["派生层能力种类", d ? String(d.derived_coverage.kinds) : "—", "画像/评估/解读等派生层 kind 数"],
  ];
  return (
    <div className="space-y-4">
      <PageHead page="P46" title="AI 质量承诺" desc="脱敏聚合指标——不含 judge 分、评测用例与 trace 明细（AI_EVAL §7.8）" />
      {d && (
        <div className="text-xs text-gray-400">
          统计周期：{d.period} · 成本计量（折算单位）：{d.cost_units.toLocaleString()} · {d.note}
        </div>
      )}
      <Panel title="质量指标（事实表聚合，真实可查）">
        <Table className="w-full text-sm">
          <TableHeader>
            <TableRow>
              <TableHead className={TH}>指标</TableHead>
              <TableHead className={TH}>当前值</TableHead>
              <TableHead className={TH}>口径与门禁</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map(([k, v, note]) => (
              <TableRow key={k}>
                <TableCell className={TD}>{k}</TableCell>
                <TableCell className={TD + " font-medium"}>{v}</TableCell>
                <TableCell className={TD + " text-gray-400 text-xs"}>{note}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Panel>
      <Panel title="轨迹质量（V3-P0-4：评过程，不只看输出）">
        <TrajectoryPanel data={traj.data?.data} />
      </Panel>
      <Panel title="成本与模型档位（V3-P2-3）">
        <CostPanel data={cost.data?.data} />
      </Panel>
      <Panel title="改进闭环（EV6：方法论改进全链——提案→评测→发布→采用/回退，可审计）">
        {improvements.data?.data ? (
          improvements.data.data.items.length ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>对象</TableHead><TableHead>触发</TableHead>
                  <TableHead>版本变更</TableHead><TableHead>状态</TableHead>
                  <TableHead>提案→批准</TableHead><TableHead>说明</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {improvements.data.data.items.map((it) => (
                  <TableRow key={it.id} data-testid="improvement-run-row">
                    <TableCell className={TD}>{it.skill_id ?? "—"}<span className="block text-xs text-muted-foreground">{it.kind}</span></TableCell>
                    <TableCell className={TD}>{it.trigger}</TableCell>
                    <TableCell className={TD}>{it.baseline_version ?? "—"} → {it.candidate_version ?? "—"}</TableCell>
                    <TableCell className={TD}><span className={`rounded px-1.5 py-0.5 text-xs ${STATUS_CLASS[it.status] ?? "bg-secondary"}`}>
                      {STATUS_LABEL[it.status] ?? it.status}</span></TableCell>
                    <TableCell className={`${TD} text-xs text-muted-foreground`}>{it.proposed_by ?? "—"} → {it.approved_by ?? "—"}</TableCell>
                    <TableCell className={`${TD} text-xs text-muted-foreground max-w-56 truncate`} title={it.notes ?? ""}>{it.notes ?? "—"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : (
            <div className="text-sm text-gray-400 py-4 text-center">暂无改进闭环记录——Skill 修订走人工 PR 时不产生本记录</div>
          )
        ) : (
          <div className="text-sm text-gray-400 py-4 text-center">加载中…</div>
        )}
        {improvements.data?.data && (
          <div className="text-xs text-muted-foreground mt-2">
            合计 {improvements.data.data.summary.total} 条 ·
            {" "}{Object.entries(improvements.data.data.summary.by_status).map(([k, n]) => `${STATUS_LABEL[k] ?? k} ${n}`).join(" / ") || "无"}
          </div>
        )}
      </Panel>
      <Panel title="承诺边界">
        <ul className="text-xs text-muted-foreground space-y-1 list-disc pl-4">
          <li>AI 产出均为建议/派生层——业务写入按 Effect 分级，写操作可撤销（72h 窗口）。</li>
          <li>所有 AI 生成内容带显式标识（不可自助关闭）+ 元数据隐式三要素。</li>
          <li>确定性规则（鉴权/账龄/状态机/公海回收）不经 LLM——AI 关停照常运行。</li>
          <li>评测红线 = 0 才发布；本页不展示 judge 分与评测用例内容（§7.8）。</li>
        </ul>
      </Panel>
    </div>
  );
}
