/** P12 商机看板：阶段分组 + 拖拽推进（阶段准入闸门：缺业务要素当场补全；终态拖入 → 中标/失标分析报告表单）。
 *  阶段流（legacy PRD §5.3 + 用户 2026-11-22 定案）：有效项目 → 投标中 → 已开标 → 中标/失标（终态）。 */
import { Button, Input, NativeSelect, Textarea } from "@/components/ui";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { useTranslation } from "react-i18next";

interface Stage { id: number; code: string; name: string; rate: number; is_terminal: boolean; end_type: number | null }
interface Opp { id: number; project_name: string; customer_id: number; stage_code: string | null; estimate_amount: number | null; end_type: number | null; owner_user_id: number | null }
interface MissingItem { field: string; label: string; type: string; options?: (number | string)[] }

const BIDDING_LABELS: Record<string, string> = { "1": "公开招标", "2": "邀请招标", "3": "定向议标" };
const LOST_REASONS: { code: string; label: string }[] = [
  { code: "price", label: "价格差距" },
  { code: "qualification", label: "资质短板" },
  { code: "technology", label: "技术方案不足" },
  { code: "competitor", label: "竞对更强" },
  { code: "give_up", label: "客户放弃" },
  { code: "other", label: "其他" },
];

/** 阶段准入闸门拦截后的「进阶补全」弹窗：当场补齐缺失要素 → 自动重推进。 */
function GateModal({ opp, stage, stageName, missing, onDone, onClose }: {
  opp: Opp; stage: string; stageName: string; missing: MissingItem[];
  onDone: () => void; onClose: () => void;
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: async () => {
      const payload: Record<string, unknown> = {};
      for (const m of missing) {
        const v = values[m.field];
        if (m.type === "select") payload[m.field] = v ? Number(v) : null;
        else if (m.type === "prerequisite") continue;
        else payload[m.field] = v || null;
      }
      await api.patch(`/opportunities/${opp.id}`, payload);
      await api.post(`/opportunities/${opp.id}/stage`, { stage_code: stage });
    },
    onSuccess: () => { onDone(); },
    onError: (e) => setErr(e instanceof Error ? e.message : "保存失败"),
  });

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-background rounded-lg p-6 w-[460px] space-y-3" onClick={(e) => e.stopPropagation()}>
        <h3 className="font-medium text-sm">进阶「{stageName || stage}」需先补全业务要素 — {opp.project_name}</h3>
        {missing.filter((m) => m.type !== "prerequisite").map((m) => (
          <div key={m.field}>
            <label className="text-xs text-muted-foreground block mb-1">{m.label} *</label>
            {m.type === "select" ? (
              <NativeSelect
                className="w-full border rounded px-3 py-2 text-sm"
                value={values[m.field] ?? ""}
                onChange={(e) => setValues({ ...values, [m.field]: e.target.value })}
              >
                <option value="">请选择</option>
                {(m.options ?? []).map((o) => (
                  <option key={String(o)} value={String(o)}>{BIDDING_LABELS[String(o)] ?? String(o)}</option>
                ))}
              </NativeSelect>
            ) : (
              <Input
                className="w-full border rounded px-3 py-2 text-sm"
                type={m.type === "datetime" ? "datetime-local" : m.type === "date" ? "date" : "text"}
                value={values[m.field] ?? ""}
                onChange={(e) => setValues({ ...values, [m.field]: e.target.value })}
              />
            )}
          </div>
        ))}
        {missing.some((m) => m.type === "prerequisite") && (
          <div className="text-xs text-amber-700 bg-amber-50 rounded px-3 py-2">
            {missing.find((m) => m.type === "prerequisite")?.label}
          </div>
        )}
        {err && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{err}</div>}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose} className="px-4 py-1.5 text-sm border rounded">取消</Button>
          <Button
            disabled={save.isPending}
            onClick={() => save.mutate()}
            className="px-4 py-1.5 text-sm bg-primary text-white rounded disabled:opacity-50"
          >
            {save.isPending ? "保存中…" : "补全并推进"}
          </Button>
        </div>
      </div>
    </div>
  );
}

/** 终态（中标/失标）拖入弹窗：先归档分析报告 → 置终态（报告归档后方可置位，legacy PRD §5.3/§5.10）。 */
function ReportModal({ opp, endType, endTypeName, onDone, onClose }: {
  opp: Opp; endType: 1 | 2; endTypeName: string;
  onDone: () => void; onClose: () => void;
}) {
  const [form, setForm] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const isWon = endType === 1;
  const dims: [string, string][] = isWon
    ? [["price_review", "报价水平（赢点）"], ["qualification", "资质匹配"], ["technology", "技术方案"], ["competitor", "客户关系"]]
    : [["price_review", "价格差距（输点）"], ["qualification", "资质短板"], ["technology", "技术不足"], ["competitor", "竞对情况"]];

  const save = useMutation({
    mutationFn: async () => {
      const summary = (form.summary ?? "").trim();
      if (summary.length < 10) {
        throw new Error(`分析摘要至少 10 个字（当前 ${summary.length} 字）`);
      }
      if (!isWon && !form.close_reason_code) {
        throw new Error("请选择输单原因");
      }
      const sections: Record<string, string> = { summary };
      for (const [k] of dims) if (form[k]) sections[k] = form[k];
      await api.post(`/opportunities/${opp.id}/win-loss-report`, { type: endType, summary, ...sections });
      await api.post(`/opportunities/${opp.id}/end`, {
        end_type: endType,
        close_reason_code: isWon ? null : (form.close_reason_code || "other"),
        end_reason: form.end_reason || null,
      });
    },
    onSuccess: onDone,
    onError: (e) => {
      if (e instanceof ApiError) {
        // 结构化明细（后端 field_validator 中文 msg / 路由 errors）优先
        const d0 = (e.detail as { detail?: { errors?: unknown } } | undefined)?.detail?.errors;
        const msg = Array.isArray(d0)
          ? (typeof d0[0] === "string" ? d0[0] : (d0[0] as { msg?: string })?.msg)
          : undefined;
        setErr(msg ?? e.message);
      } else setErr(e instanceof Error ? e.message : "保存失败");
    },
  });

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-background rounded-lg p-6 w-[520px] space-y-3 max-h-[85vh] overflow-auto" onClick={(e) => e.stopPropagation()}>
        <h3 className="font-medium text-sm">置「{endTypeName}」需先归档{isWon ? "中标" : "失标"}分析报告 — {opp.project_name}</h3>
        <div>
          <label className="text-xs text-muted-foreground block mb-1">
            分析摘要（必填，≥10 字）* <span className={(form.summary ?? "").trim().length >= 10 ? "text-green-600" : "text-amber-600"}>
              当前 {(form.summary ?? "").trim().length} 字
            </span>
          </label>
          <Textarea
            className="w-full border rounded px-3 py-2 text-sm" rows={3}
            placeholder={isWon ? "赢点小结：为什么中标…" : "输点小结：为什么失标…"}
            value={form.summary ?? ""}
            onChange={(e) => setForm({ ...form, summary: e.target.value })}
          />
        </div>
        {dims.map(([k, label]) => (
          <div key={k}>
            <label className="text-xs text-muted-foreground block mb-1">{label}</label>
            <Input className="w-full border rounded px-3 py-2 text-sm" value={form[k] ?? ""}
              onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
          </div>
        ))}
        {!isWon && (
          <>
            <div>
              <label className="text-xs text-muted-foreground block mb-1">输单原因 *</label>
              <NativeSelect className="w-full border rounded px-3 py-2 text-sm" value={form.close_reason_code ?? ""}
                onChange={(e) => setForm({ ...form, close_reason_code: e.target.value })}>
                <option value="">请选择</option>
                {LOST_REASONS.map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}
              </NativeSelect>
            </div>
            <div>
              <label className="text-xs text-muted-foreground block mb-1">输单备注</label>
              <Input className="w-full border rounded px-3 py-2 text-sm" value={form.end_reason ?? ""}
                onChange={(e) => setForm({ ...form, end_reason: e.target.value })} />
            </div>
          </>
        )}
        {err && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{err}</div>}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose} className="px-4 py-1.5 text-sm border rounded">取消</Button>
          <Button disabled={save.isPending} onClick={() => save.mutate()}
            className={`px-4 py-1.5 text-sm text-white rounded disabled:opacity-50 ${isWon ? "bg-green-600" : "bg-red-600"}`}>
            {save.isPending ? "归档中…" : `归档报告并置「${endTypeName}」`}
          </Button>
        </div>
      </div>
    </div>
  );
}

export default function OpportunityBoard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [dragId, setDragId] = useState<number | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [gate, setGate] = useState<{ opp: Opp; stage: string; missing: MissingItem[] } | null>(null);
  const [report, setReport] = useState<{ opp: Opp; endType: 1 | 2; endTypeName: string } | null>(null);

  const stages = useQuery({ queryKey: ["stages"], queryFn: () => api.get<Stage[]>("/fields-flow/stages") });
  const opps = useQuery({ queryKey: ["opps-board"], queryFn: () => api.get<Opp[]>("/opportunities?page_size=500") });
  const stageName = (stages.data?.data ?? []).find((s) => s.code === gate?.stage)?.name ?? gate?.stage ?? "";
  const allStages = stages.data?.data ?? [];

  const advance = useMutation({
    mutationFn: ({ id, stage }: { id: number; stage: string; card: Opp }) => api.post(`/opportunities/${id}/stage`, { stage_code: stage }),
    onSuccess: () => { setMsg(null); setGate(null); qc.invalidateQueries({ queryKey: ["opps-board"] }); },
    onError: (e, variables) => {
      if (e instanceof ApiError) {
        const detail = (e.detail as { detail?: { missing?: MissingItem[]; errors?: string[] } } | undefined)?.detail;
        if (e.code === "STAGE.GATE_NOT_PASSED" && detail?.missing?.length) {
          // 用 variables.card（drop 时 dragId 已被清空，不能回查 state）
          setGate({ opp: variables.card, stage: variables.stage, missing: detail.missing });
          setMsg(null);
          return;
        }
        setMsg(`阶段推进失败：${detail?.errors?.[0] ?? e.message}`);
      } else setMsg("阶段推进失败");
    },
  });

  const drop = (s: Stage) => {
    if (dragId == null) return;
    const card = (opps.data?.data ?? []).find((c) => c.id === dragId);
    if (!card || card.stage_code === s.code) { setDragId(null); return; }
    // 终态列（中标/失标）：走「分析报告归档 → 置终态」流程，不是普通阶段推进
    if (s.is_terminal && (s.end_type === 1 || s.end_type === 2)) {
      setReport({ opp: card, endType: s.end_type as 1 | 2, endTypeName: s.name });
      setDragId(null);
      return;
    }
    if (s.is_terminal && s.end_type === 3) {
      // 合同签订：中标（end_type=1）后拖入即置「合同签订」；未中标会被闸门拦
      api.post(`/opportunities/${card.id}/end`, { end_type: 3 })
        .then(() => { setMsg(null); qc.invalidateQueries({ queryKey: ["opps-board"] }); })
        .catch((e) => setMsg(e instanceof ApiError
          ? ((e.detail as { detail?: { errors?: string[] } } | undefined)?.detail?.errors?.[0] ?? e.message)
          : "置合同签订失败"));
      setDragId(null);
      return;
    }
    advance.mutate({ id: dragId, stage: s.code, card });
    setDragId(null);
  };

  const cols = allStages; // 终态列（中标/失标/关闭）同样渲染，拖入走报告/关闭流程
  const cards = opps.data?.data ?? [];
  const live = cards.filter((o) => o.end_type == null);
  const ended = cards.filter((o) => o.end_type != null);

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">{t("board.title")}</h2>
      {msg && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{msg}</div>}
      <div className="text-xs text-gray-400">{t("board.gateHint")}</div>
      <div className="flex gap-3 overflow-x-auto pb-2">
        {cols.map((s) => {
          const list = live.filter((c) => c.stage_code === s.code);
          const endedList = ended.filter((c) => c.stage_code === s.code);
          return (
            <div
              key={s.code}
              className={`w-60 shrink-0 rounded-lg p-2 ${s.is_terminal ? "bg-secondary/70" : "bg-secondary"}`}
              onDragOver={(e) => e.preventDefault()}
              onDrop={() => drop(s)}
            >
              <div className="flex items-center justify-between px-2 py-1.5 text-sm font-medium text-muted-foreground">
                <span>{s.name}{s.rate ? `（${s.rate}%）` : ""}</span>
                <span className="text-xs bg-background rounded px-1.5 py-0.5 text-muted-foreground">{list.length + endedList.length}</span>
              </div>
              <div className="space-y-2 mt-1 min-h-24">
                {list.map((c) => (
                  <div
                    key={c.id}
                    draggable
                    onDragStart={() => setDragId(c.id)}
                    className="bg-background rounded shadow-sm px-3 py-2 text-sm cursor-grab active:cursor-grabbing hover:shadow"
                  >
                    <div className="font-medium truncate">{c.project_name}</div>
                    <div className="text-xs text-gray-400 mt-0.5">
                      {c.estimate_amount != null ? `${Number(c.estimate_amount).toLocaleString()} 元` : t("board.noAmount")}
                    </div>
                  </div>
                ))}
                {endedList.map((c) => (
                  <div
                    key={c.id}
                    draggable={c.end_type === 1}
                    onDragStart={() => c.end_type === 1 && setDragId(c.id)}
                    className={`bg-secondary rounded px-3 py-2 text-sm ${c.end_type === 1 ? "cursor-grab opacity-75" : "opacity-60"}`}
                    title={c.end_type === 1 ? "中标后拖至「合同签订」列完成签约" : undefined}
                  >
                    <div className="font-medium truncate line-through">{c.project_name}</div>
                    {c.end_type === 1 && <div className="text-[10px] text-gray-400 mt-0.5">可拖至「合同签订」</div>}
                  </div>
                ))}
                {!list.length && !endedList.length && <div className="text-xs text-muted-foreground text-center py-4">{t("board.emptyCol")}</div>}
              </div>
            </div>
          );
        })}
        {!stages.isLoading && !cols.length && (
          <div className="text-sm text-gray-400">{t("board.noTemplate")}</div>
        )}
      </div>
      {gate && (
        <GateModal
          opp={gate.opp}
          stage={gate.stage}
          stageName={stageName}
          missing={gate.missing}
          onDone={() => { setGate(null); qc.invalidateQueries({ queryKey: ["opps-board"] }); }}
          onClose={() => setGate(null)}
        />
      )}
      {report && (
        <ReportModal
          opp={report.opp}
          endType={report.endType}
          endTypeName={report.endTypeName}
          onDone={() => { setReport(null); qc.invalidateQueries({ queryKey: ["opps-board"] }); }}
          onClose={() => setReport(null)}
        />
      )}
    </div>
  );
}
