/** P44 AI 治理台（I5 首次）：止血/AUTO_WRITE 状态、Plan 确认记录与统计、auto_applied 撤销、
 * overlay 六键（双人确认/只降不升/单管理员 24h 冷却）、observe 窗口达成（GATE-2 机检证据源）、用量。
 * 完整版（止血四档/连接器 consent/批量补救）随 I8。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";
import { UndoCard } from "./aiui";
import { AiSkillDraftsPanel } from "@/components/AiSkillDraftsPanel";
import { AiManagedConfigPanel } from "@/components/AiManagedConfigPanel";

// 撤销窗口截止展示（后端 72h 可配 24h–7d 裁决为准——前端按 +72h 估显示值）
const undoDeadline = (time: string) => {
  const t = new Date(time);
  if (Number.isNaN(t.getTime())) return undefined;
  return new Date(t.getTime() + 72 * 3600 * 1000).toLocaleString();
};

interface Overview {
  kill_switch: boolean; auto_write: boolean;
  plan_counts: Record<string, number>; auto_executed: number; undone: number;
  undo_rate: number | null; g2_5_threshold: number;
  usage: { tokens_in: number; tokens_out: number; llm_calls: number; agent_runs: number };
}
interface OverlayRow {
  id: string; agent_id: string; skill: string | null; overlay: Record<string, unknown>;
  state: string; proposed_by: string; confirmed_by: string | null;
  cooling_until: string | null; note: string | null; time: string;
}
interface ObserveRow { agent_id: string; skill: string | null; count: number; span_days: number; satisfied: boolean }
interface PlanRow {
  id: string; agent_id: string; op: string; status: string; target_type: string | null;
  diff: { tool_call?: { tool_id: string; args: Record<string, unknown> } }; reason: string | null;
  error: string | null; proposed_name: string | null; confirmed_by: string | null;
  expires_at: string; executed_at: string | null; time: string;
}
interface AutoAction {
  id: string; tool_id: string | null; status: string; args: Record<string, unknown> | null; time: string;
}
interface SkillRow {
  skill_id: string; version: string; domain: string; agents: string[]; status: string;
  gray_tenants: string[]; quarantine_reason: string | null; superseded_by: string | null; time: string;
}
interface SkillOverlayRow {
  id: string; skill_id: string; base_version: string; overlay_schema_version: number;
  patch: Record<string, unknown>; state: string; compatible: boolean;
  compatibility_reason: string | null; proposed_by: string; confirmed_by: string | null;
  cooling_until: string | null; effective_from: string | null; rebased_to: string | null;
  audit_note: string | null; time: string;
}
const PLAN_STATUS: Record<string, [string, string]> = {
  pending: ["待确认", "bg-amber-100 text-amber-700"], accepted: ["已接受", "bg-blue-100 text-blue-700"],
  modified: ["已修改", "bg-blue-100 text-blue-700"], rejected: ["已拒绝", "bg-secondary text-muted-foreground"],
  expired: ["已过期", "bg-secondary text-gray-400"], stale: ["已失效", "bg-orange-100 text-orange-700"],
  executed: ["已执行", "bg-green-100 text-green-700"], execution_failed: ["执行失败", "bg-red-100 text-red-700"],
};

export default function AiGovernance() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const [ovForm, setOvForm] = useState({ agent_id: "m0_copilot", max_effect: "CONFIRM_WRITE", autonomy: "observe", disable: false, note: "" });
  const [skillForm, setSkillForm] = useState({ key: "", status: "active", disable: false, max_effect: "", note: "" });

  const overview = useQuery({ queryKey: ["gov-overview"], queryFn: () => api.get<Overview>("/ai/gov/overview") });
  const overlays = useQuery({ queryKey: ["gov-overlays"], queryFn: () => api.get<OverlayRow[]>("/ai/gov/overlays") });
  const observe = useQuery({ queryKey: ["gov-observe"], queryFn: () => api.get<ObserveRow[]>("/ai/gov/observe") });
  const plans = useQuery({ queryKey: ["gov-plans"], queryFn: () => api.get<{ plans: PlanRow[]; auto_actions: AutoAction[] }>("/ai/gov/plans") });
  const registry = useQuery({ queryKey: ["skill-registry"], queryFn: () => api.get<SkillRow[]>("/ai/skills/registry") });
  const skillOverlays = useQuery({ queryKey: ["skill-overlays"], queryFn: () => api.get<SkillOverlayRow[]>("/ai/skills/overlays") });

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["gov-overview"] });
    void qc.invalidateQueries({ queryKey: ["gov-overlays"] });
    void qc.invalidateQueries({ queryKey: ["gov-plans"] });
    void qc.invalidateQueries({ queryKey: ["ai-actions"] });
    void qc.invalidateQueries({ queryKey: ["skill-registry"] });
    void qc.invalidateQueries({ queryKey: ["skill-overlays"] });
  };

  const proposeOv = useMutation({
    mutationFn: () => {
      const overlay: Record<string, unknown> = {};
      if (ovForm.disable) overlay.disable = true;
      if (ovForm.max_effect) overlay.max_effect = ovForm.max_effect;
      if (ovForm.autonomy) overlay.autonomy = ovForm.autonomy;
      return api.post("/ai/gov/overlays", { agent_id: ovForm.agent_id, skill: null, overlay, note: ovForm.note || null });
    },
    onSuccess: () => { setMsg("overlay 已发起（待第二位管理员确认；单管理员租户须过 24h 冷却）"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "发起失败"),
  });
  const confirmOv = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: string }) =>
      api.post(`/ai/gov/overlays/${id}/confirm`, { decision }),
    onSuccess: () => { setMsg("overlay 已处理"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "操作失败"),
  });
  const decidePlan = useMutation({
    mutationFn: ({ id, action, note }: { id: string; action: string; note?: string }) =>
      api.post(`/ai/gov/plans/${id}/${action}`, { note: note ?? null }),
    onSuccess: (_r, v) => { setMsg(v.action === "accept" ? "Plan 已确认并执行" : "Plan 已拒绝"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "操作失败"),
  });
  // 撤销交互已收口到 UndoCard 组件（aiui.tsx）——撤销后经 onUndone 回调 refresh
  const toggleAuto = useMutation({
    mutationFn: (enabled: boolean) => api.post("/flags/set", { flag_key: "ff_auto_write", enabled, scope: "tenant" }),
    onSuccess: () => { setMsg("AUTO_WRITE 已更新（GATE-2 机检把关：observe 窗口未跑满会被拒）"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "操作失败"),
  });

  // W3 技能生命周期：平台状态迁移（平台运营白名单）+ 租户 overlay（只收窄/双人确认）
  const skillPair = () => {
    const i = skillForm.key.lastIndexOf("@");
    return i > 0 ? [skillForm.key.slice(0, i), skillForm.key.slice(i + 1)] : ["", ""];
  };
  const changeSkillStatus = useMutation({
    mutationFn: () => {
      const [sid, ver] = skillPair();
      return api.post(`/ai/skills/registry/${sid}/versions/${ver}/status`,
        { status: skillForm.status, reason: skillForm.note || null });
    },
    onSuccess: () => { setMsg("技能状态已更新（active/gray 唯一性由 DB 兜底）"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "状态变更失败（需平台运营白名单）"),
  });
  const proposeSkillOverlay = useMutation({
    mutationFn: () => {
      const [sid] = skillPair();
      const patch: Record<string, unknown> = {};
      if (skillForm.disable) patch.disable = true;
      if (skillForm.max_effect) patch.max_effect = skillForm.max_effect;
      return api.post("/ai/skills/overlays", { skill_id: sid, patch, note: skillForm.note || null });
    },
    onSuccess: () => { setMsg("技能 overlay 已发起（待另一位管理员确认；单管理员 24h 冷却）"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "发起失败"),
  });
  const confirmSkillOverlay = useMutation({
    mutationFn: (id: string) => api.post(`/ai/skills/overlays/${id}/confirm`, {}),
    onSuccess: () => { setMsg("技能 overlay 已生效（运行期 resolve_skill 立即按新约束装配）"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "确认失败"),
  });
  const suspendSkillOverlay = useMutation({
    mutationFn: (id: string) => api.post(`/ai/skills/overlays/${id}/suspend`, { note: "治理台暂停" }),
    onSuccess: () => { setMsg("技能 overlay 已暂停（恢复走重新确认）"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "暂停失败"),
  });

  const ov = overview.data?.data;
  const pc = ov?.plan_counts ?? {};
  const ovl = overlays.data?.data;
  const skillRows = registry.data?.data ?? [];
  const skOverlays = skillOverlays.data?.data ?? [];
  const effective = (overlays.data as unknown as { effective?: Record<string, unknown> } | undefined)?.effective;
  const undoRateBad = ov?.undo_rate != null && ov.undo_rate > ov.g2_5_threshold;

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">AI 治理台 <span className="text-xs text-gray-400 font-normal">P44 · 止血 / Plan 确认 / 自动执行与撤销 / overlay / GATE-2</span></h2>
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}

      <div className="grid grid-cols-4 gap-3 text-sm">
        <div className="bg-background rounded-lg shadow px-4 py-3">
          <div className="text-gray-400 text-xs">全局止血</div>
          <div className={`text-lg font-semibold ${ov?.kill_switch ? "text-destructive" : "text-green-700"}`}>
            {ov?.kill_switch ? "止血中" : "正常"}
          </div>
        </div>
        <div className="bg-background rounded-lg shadow px-4 py-3">
          <div className="text-gray-400 text-xs">AUTO_WRITE（G2-4 低风险白名单）</div>
          <div className={`text-lg font-semibold ${ov?.auto_write ? "text-blue-700" : "text-gray-400"}`}>
            {ov?.auto_write ? "已开启" : "关闭（提案制）"}
          </div>
          <Button variant="link" className="text-xs mt-1"
            onClick={() => toggleAuto.mutate(!ov?.auto_write)}>
            {ov?.auto_write ? "关闭" : "开启（机检 GATE-2）"}
          </Button>
        </div>
        <div className="bg-background rounded-lg shadow px-4 py-3">
          <div className="text-gray-400 text-xs">自动执行 / 撤销</div>
          <div className="text-lg font-semibold">{ov?.auto_executed ?? 0} / {ov?.undone ?? 0}</div>
          {ov?.undo_rate != null && (
            <div className={`text-xs ${undoRateBad ? "text-destructive" : "text-gray-400"}`}>
              撤销率 {(ov.undo_rate * 100).toFixed(1)}%（G2-5 阈值 {(ov.g2_5_threshold * 100).toFixed(0)}%）
            </div>
          )}
        </div>
        <div className="bg-background rounded-lg shadow px-4 py-3">
          <div className="text-gray-400 text-xs">Plan（待确认/执行/失败）</div>
          <div className="text-lg font-semibold">{pc.pending ?? 0} / {pc.executed ?? 0} / {pc.execution_failed ?? 0}</div>
          <div className="text-xs text-gray-400">tokens {((ov?.usage.tokens_in ?? 0) / 1000).toFixed(0)}k in · {((ov?.usage.tokens_out ?? 0) / 1000).toFixed(0)}k out</div>
        </div>
      </div>

      <AiSkillDraftsPanel />
      <AiManagedConfigPanel />

      <div className="bg-background rounded-lg shadow overflow-hidden">
        <div className="px-4 py-2.5 text-sm font-medium text-muted-foreground border-b">Plan 确认记录（P43 提案记录 · ADR-019 单轨 ai_plan）</div>
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow>
              <TableHead className="text-left px-4 py-2">时间</TableHead><TableHead className="text-left px-4 py-2">op</TableHead>
              <TableHead className="text-left px-4 py-2">状态</TableHead><TableHead className="text-left px-4 py-2">发起人</TableHead>
              <TableHead className="text-left px-4 py-2">内容</TableHead><TableHead className="text-left px-4 py-2">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {(plans.data?.data?.plans ?? []).map((p) => {
              const st = PLAN_STATUS[p.status] ?? [p.status, "bg-secondary"];
              return (
                <TableRow key={p.id} className="border-t hover:bg-secondary align-top">
                  <TableCell className="px-4 py-2 text-muted-foreground whitespace-nowrap">{fmtTime(p.time)}</TableCell>
                  <TableCell className="px-4 py-2 font-mono text-xs">{p.op}<div className="text-[10px] text-gray-400">{p.agent_id}</div></TableCell>
                  <TableCell className="px-4 py-2"><span className={`text-xs rounded px-1.5 py-0.5 ${st[1]}`}>{st[0]}</span>
                    {p.error && <div className="text-[10px] text-destructive max-w-[200px]">{p.error}</div>}</TableCell>
                  <TableCell className="px-4 py-2 text-xs">{p.proposed_name ?? "-"}
                    <div className="text-[10px] text-gray-400">确认人 {p.confirmed_by ?? "-"}</div></TableCell>
                  <TableCell className="px-4 py-2 text-xs max-w-[280px]">
                    <div className="font-mono truncate" title={JSON.stringify(p.diff?.tool_call?.args ?? {})}>
                      {JSON.stringify(p.diff?.tool_call?.args ?? {})}
                    </div>
                    {p.reason && <div className="text-gray-400 text-[10px]">依据：「{p.reason}」</div>}
                  </TableCell>
                  <TableCell className="px-4 py-2 space-x-2">
                    {p.status === "pending" && (
                      <>
                        <Button className="text-green-700 border border-green-300 rounded px-2 py-0.5 text-xs"
                          disabled={decidePlan.isPending}
                          onClick={() => decidePlan.mutate({ id: p.id, action: "accept" })}>确认执行</Button>
                        <Button className="text-destructive border border-destructive/40 rounded px-2 py-0.5 text-xs"
                          onClick={() => decidePlan.mutate({ id: p.id, action: "reject", note: "治理台拒绝" })}>拒绝</Button>
                      </>
                    )}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
        {!(plans.data?.data?.plans ?? []).length && (
          <div className="p-6 text-sm text-gray-400 text-center">暂无 Plan（AI 写意图确认后落 ai_plan 账本）</div>
        )}
      </div>

      <div className="bg-background rounded-lg shadow overflow-hidden">
        <div className="px-4 py-2.5 text-sm font-medium text-muted-foreground border-b">自动执行记录（G2-4 白名单 · 撤销窗口 72h）</div>
        <div className="divide-y text-sm">
          {(plans.data?.data?.auto_actions ?? []).map((a) => (
            a.status === "auto_applied" ? (
              // C-R10/P1-05：可撤销卡组件接入（撤销走 /ai/gov/actions/{id}/undo；UNDO.EXPIRED/CONFLICT 后端裁决）
              <div key={a.id} className="px-4 py-2 flex items-center gap-3">
                <span className="font-mono text-xs">{a.tool_id}</span>
                <span className="text-xs rounded px-1.5 py-0.5 bg-blue-100 text-blue-700">自动执行</span>
                <UndoCard actionId={a.id} title={`自动动作：${a.tool_id ?? "tool"}`}
                         detail={JSON.stringify(a.args ?? {}).slice(0, 120)}
                         deadline={undoDeadline(a.time)} onUndone={() => { setMsg("已撤销（回滚）"); refresh(); }} />
                <span className="ml-auto text-xs text-gray-400">{fmtTime(a.time)}</span>
              </div>
            ) : (
              <div key={a.id} className="px-4 py-2 flex items-center gap-3">
                <span className="font-mono text-xs">{a.tool_id}</span>
                <span className="text-xs rounded px-1.5 py-0.5 bg-secondary text-muted-foreground">已撤销</span>
                <span className="text-xs text-gray-400 truncate max-w-[320px]" title={JSON.stringify(a.args ?? {})}>{JSON.stringify(a.args ?? {})}</span>
                <span className="ml-auto text-xs text-gray-400">{fmtTime(a.time)}</span>
              </div>
            )
          ))}
          {!(plans.data?.data?.auto_actions ?? []).length && (
            <div className="p-6 text-sm text-gray-400 text-center">暂无自动执行（ff_auto_write 开启 + 低风险白名单 + overlay=L1 时生效）</div>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div className="bg-background rounded-lg shadow p-4 space-y-2">
          <div className="text-sm font-medium text-muted-foreground">自治 overlay（六键只降不升 · 双人确认〔R46〕）</div>
          {effective && Object.keys(effective).length > 0 && (
            <div className="text-xs bg-green-50 text-green-800 rounded px-2 py-1 font-mono">
              当前生效：{JSON.stringify(effective)}
            </div>
          )}
          <div className="flex flex-wrap gap-2 items-center text-xs">
            <Input className="border rounded px-2 py-1 w-28" value={ovForm.agent_id} onChange={(e) => setOvForm({ ...ovForm, agent_id: e.target.value })} title="agent_id" />
            <NativeSelect className="border rounded px-2 py-1" value={ovForm.max_effect} onChange={(e) => setOvForm({ ...ovForm, max_effect: e.target.value })}>
              {["READ", "AUTO_WRITE", "CONFIRM_WRITE"].map((v) => <option key={v} value={v}>max_effect={v}</option>)}
            </NativeSelect>
            <NativeSelect className="border rounded px-2 py-1" value={ovForm.autonomy} onChange={(e) => setOvForm({ ...ovForm, autonomy: e.target.value })}>
              {["L0", "observe", "L1"].map((v) => <option key={v} value={v}>autonomy={v}</option>)}
            </NativeSelect>
            <label className="flex items-center gap-1"><Input type="checkbox" checked={ovForm.disable}
              onChange={(e) => setOvForm({ ...ovForm, disable: e.target.checked })} />disable</label>
            <Input className="border rounded px-2 py-1 flex-1" placeholder="备注（可选）" value={ovForm.note}
              onChange={(e) => setOvForm({ ...ovForm, note: e.target.value })} />
            <Button className="bg-primary text-white rounded px-3 py-1" disabled={proposeOv.isPending}
              onClick={() => proposeOv.mutate()}>发起</Button>
          </div>
          <div className="divide-y text-xs">
            {(ovl ?? []).map((r) => (
              <div key={r.id} className="py-1.5 flex items-center gap-2">
                <span className="font-mono">{r.agent_id}{r.skill ? `@${r.skill}` : ""}</span>
                <span className="font-mono text-muted-foreground truncate max-w-[220px]">{JSON.stringify(r.overlay)}</span>
                <span className={`rounded px-1.5 py-0.5 ${r.state === "effective" ? "bg-green-100 text-green-700" : r.state === "pending_confirm" ? "bg-amber-100 text-amber-700" : "bg-secondary text-muted-foreground"}`}>
                  {r.state === "pending_confirm" ? "待确认" : r.state === "effective" ? "生效" : r.state}
                </span>
                {r.cooling_until && r.state === "pending_confirm" && (
                  <span className="text-gray-400">冷却至 {fmtTime(r.cooling_until)}</span>
                )}
                <span className="ml-auto text-gray-400">{fmtTime(r.time)}</span>
                {r.state === "pending_confirm" && (
                  <>
                    <Button className="text-green-700 border border-green-300 rounded px-2 py-0.5" disabled={confirmOv.isPending}
                      onClick={() => confirmOv.mutate({ id: r.id, decision: "confirm" })}>确认</Button>
                    <Button className="text-destructive border border-destructive/40 rounded px-2 py-0.5"
                      onClick={() => confirmOv.mutate({ id: r.id, decision: "reject" })}>拒绝</Button>
                  </>
                )}
              </div>
            ))}
          </div>
        </div>

        <div className="bg-background rounded-lg shadow p-4 space-y-2">
          <div className="text-sm font-medium text-muted-foreground">observe 窗口达成（GATE-2 G2-1 机检：≥7 天或 ≥200 次）</div>
          <div className="divide-y text-xs">
            {(observe.data?.data ?? []).map((r) => (
              <div key={`${r.agent_id}-${r.skill ?? "-"}`} className="py-1.5 flex items-center gap-2">
                <span className="font-mono">{r.agent_id}{r.skill ? `@${r.skill}` : ""}</span>
                <span className="text-muted-foreground">{r.count} 次 · {r.span_days} 天</span>
                <span className={`ml-auto rounded px-1.5 py-0.5 ${r.satisfied ? "bg-green-100 text-green-700" : "bg-amber-100 text-amber-700"}`}>
                  {r.satisfied ? "✓ 达成（可配 L1）" : "未达成（L1 被拒）"}
                </span>
              </div>
            ))}
            {!(observe.data?.data ?? []).length && (
              <div className="py-4 text-gray-400 text-center">暂无 observe 记录（AI 写意图判定链留痕自动累积）</div>
            )}
          </div>
          <div className="text-[10px] text-gray-400">
            机检口径：开启 ff_auto_write / 配 autonomy=L1 时服务端校验窗口，未达成返回 GATE2.NOT_SATISFIED 并留痕审计。
          </div>
        </div>
      </div>

      <div className="bg-background rounded-lg shadow p-4 space-y-2">
        <div className="text-sm font-medium text-muted-foreground">
          W3 技能生命周期（active/gray/deprecated/quarantined · 租户 overlay 只收窄 · 运行期 resolve_skill 立即生效）
        </div>
        <div className="flex flex-wrap gap-2 items-center text-xs">
          <NativeSelect className="border rounded px-2 py-1 min-w-[240px]" value={skillForm.key}
            onChange={(e) => setSkillForm({ ...skillForm, key: e.target.value })}>
            <option value="">选择技能版本…</option>
            {skillRows.map((r) => (
              <option key={`${r.skill_id}@${r.version}`} value={`${r.skill_id}@${r.version}`}>
                {r.skill_id}@{r.version} · {r.status}
              </option>
            ))}
          </NativeSelect>
          <NativeSelect className="border rounded px-2 py-1" value={skillForm.status}
            onChange={(e) => setSkillForm({ ...skillForm, status: e.target.value })}>
            {["active", "gray", "candidate", "deprecated", "quarantined"].map((v) => <option key={v} value={v}>{v}</option>)}
          </NativeSelect>
          <Button className="border border-border rounded px-2 py-1" disabled={!skillForm.key || changeSkillStatus.isPending}
            onClick={() => changeSkillStatus.mutate()}>提交状态（平台运营）</Button>
          <span className="text-muted-foreground">|</span>
          <label className="flex items-center gap-1"><Input type="checkbox" checked={skillForm.disable}
            onChange={(e) => setSkillForm({ ...skillForm, disable: e.target.checked })} />disable</label>
          <NativeSelect className="border rounded px-2 py-1" value={skillForm.max_effect}
            onChange={(e) => setSkillForm({ ...skillForm, max_effect: e.target.value })}>
            <option value="">max_effect 不变</option>
            {["READ", "AUTO_WRITE", "CONFIRM_WRITE", "FORBIDDEN"].map((v) => <option key={v} value={v}>{v}</option>)}
          </NativeSelect>
          <Input className="border rounded px-2 py-1 flex-1" placeholder="原因/备注（可选）" value={skillForm.note}
            onChange={(e) => setSkillForm({ ...skillForm, note: e.target.value })} />
          <Button className="bg-primary text-white rounded px-3 py-1"
            disabled={!skillForm.key || (!skillForm.disable && !skillForm.max_effect) || proposeSkillOverlay.isPending}
            onClick={() => proposeSkillOverlay.mutate()}>发起租户 overlay</Button>
        </div>
        <div className="grid grid-cols-2 gap-4 text-xs">
          <div>
            <div className="text-gray-400 mb-1">平台状态（读面对租户管理员开放；写面仅平台运营白名单）</div>
            <div className="divide-y">
              {skillRows.map((r) => (
                <div key={`${r.skill_id}@${r.version}`} className="py-1.5 flex items-center gap-2">
                  <span className="font-mono">{r.skill_id}@{r.version}</span>
                  <span className={`rounded px-1.5 py-0.5 ${
                    r.status === "active" ? "bg-green-100 text-green-700"
                      : r.status === "gray" ? "bg-amber-100 text-amber-700"
                        : r.status === "quarantined" ? "bg-red-100 text-red-700"
                          : "bg-secondary text-muted-foreground"}`}>{r.status}</span>
                  {r.gray_tenants.length > 0 && <span className="text-gray-400">灰度 {r.gray_tenants.length} 租户</span>}
                  {r.quarantine_reason && <span className="text-destructive truncate max-w-[180px]">{r.quarantine_reason}</span>}
                  <span className="ml-auto text-gray-400">{fmtTime(r.time)}</span>
                </div>
              ))}
              {!skillRows.length && <div className="py-4 text-gray-400 text-center">暂无技能注册记录</div>}
            </div>
          </div>
          <div>
            <div className="text-gray-400 mb-1">本租户技能 overlay（六键只降不升；确认人 ≠ 提交人）</div>
            <div className="divide-y">
              {skOverlays.map((r) => (
                <div key={r.id} className="py-1.5 flex items-center gap-2">
                  <span className="font-mono">{r.skill_id}@{r.base_version}</span>
                  <span className="font-mono text-muted-foreground truncate max-w-[160px]">{JSON.stringify(r.patch)}</span>
                  <span className={`rounded px-1.5 py-0.5 ${
                    r.state === "effective" ? "bg-green-100 text-green-700"
                      : r.state === "pending_confirm" ? "bg-amber-100 text-amber-700"
                        : r.state === "needs_reconfirm" ? "bg-orange-100 text-orange-700"
                          : "bg-secondary text-muted-foreground"}`}>{r.state}</span>
                  {!r.compatible && <span className="text-orange-600" title={r.compatibility_reason ?? ""}>不兼容</span>}
                  {r.cooling_until && r.state === "pending_confirm" && (
                    <span className="text-gray-400">冷却至 {fmtTime(r.cooling_until)}</span>)}
                  <span className="ml-auto text-gray-400">{fmtTime(r.time)}</span>
                  {(r.state === "pending_confirm" || r.state === "needs_reconfirm" || !r.compatible) && (
                    <Button className="text-green-700 border border-green-300 rounded px-2 py-0.5"
                      disabled={confirmSkillOverlay.isPending}
                      onClick={() => confirmSkillOverlay.mutate(r.id)}>确认</Button>
                  )}
                  {r.state === "effective" && (
                    <Button className="text-destructive border border-destructive/40 rounded px-2 py-0.5"
                      disabled={suspendSkillOverlay.isPending}
                      onClick={() => suspendSkillOverlay.mutate(r.id)}>暂停</Button>
                  )}
                </div>
              ))}
              {!skOverlays.length && (
                <div className="py-4 text-gray-400 text-center">暂无技能 overlay（disable/max_effect/tighten 可收窄本租户）</div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
