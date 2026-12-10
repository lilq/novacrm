/** P62 审批组策略（I7，PRD §5.4）：租户管理员按单据类型配置审批流（节点顺序、审批人解析方式、时限）。
 * 1–5 个节点顺序执行；未配置的单据类型用默认的单节点模板。集团审批节点由集团的集团角色与管辖范围解析审批人。 */
import { Button, Input, NativeSelect } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useMe, isTenantAdmin } from "@/hooks/useMe";
import { Badge, BTN, BTN_PLAIN, CARD, INPUT, Notice, PageHead, errMsg, useMsg } from "./i7ui";

interface FlowNode { seq: number; node_type: string; resolver: Record<string, unknown>; sla_hours: number | null }
interface Flow { flow_id: string; biz_type: string; biz_label: string; status: number; version: number; nodes: FlowNode[] }

const BIZ: [string, string][] = [
  ["contract", "合同"], ["receivables", "回款"], ["contract_void", "合同作废"], ["target_review", "目标审核"], ["perf_plan", "绩效计划"],
];
const NODE_LABELS: Record<string, string> = { dept_manager: "部门负责人", users_or: "指定人员（任一）", group_approval: "集团审批组" };
const SCOPE_LABELS: Record<string, string> = { managed: "按管辖范围匹配（默认）", all: "集团角色全员", fixed: "指定集团成员" };
const GROUP_ROLES: [string, string][] = [["group_approver", "集团审批人"], ["group_manager", "集团管理人员"], ["group_admin", "集团账户管理员"]];

type Draft = { node_type: string; resolver: Record<string, unknown>; sla_hours: string };
const toDraft = (n: FlowNode): Draft => ({ node_type: n.node_type, resolver: { ...n.resolver }, sla_hours: n.sla_hours === null ? "" : String(n.sla_hours) });
const blank = (): Draft => ({ node_type: "dept_manager", resolver: { org_up_level: 1 }, sla_hours: "48" });

export default function ApprovalFlows() {
  const me = useMe();
  const qc = useQueryClient();
  const m = useMsg();
  const [biz, setBiz] = useState("target_review");
  const [draft, setDraft] = useState<Draft[] | null>(null);

  const flows = useQuery({ queryKey: ["approval-flows"], queryFn: () => api.get<Flow[]>("/approvals/flows") });
  const current = flows.data?.data.find((f) => f.biz_type === biz);
  const nodes = draft ?? current?.nodes.map(toDraft) ?? [blank()];

  const save = useMutation({
    mutationFn: () => api.put<{ version: number }>(`/approvals/flows/${biz}`, {
      nodes: nodes.map((n) => ({
        node_type: n.node_type,
        resolver: Object.fromEntries(Object.entries(n.resolver).filter(([, v]) => v !== "" && v !== undefined && !(Array.isArray(v) && !v.length))),
        sla_hours: n.sla_hours ? Number(n.sla_hours) : null,
      })),
    }),
    onSuccess: (d) => { m.ok(`审批流已保存（版本 ${d.data.version}）。在途单据已解析的节点不变更，未解析的后续节点按新配置解析`); setDraft(null); void qc.invalidateQueries({ queryKey: ["approval-flows"] }); },
    onError: (e) => m.err(e, "保存失败"),
  });

  const setNode = (i: number, patch: Partial<Draft>) => setDraft(nodes.map((n, j) => (j === i ? { ...n, ...patch } : n)));
  const setResolver = (i: number, k: string, v: unknown) => setNode(i, { resolver: { ...nodes[i].resolver, [k]: v } });
  const move = (i: number, dir: -1 | 1) => {
    const arr = [...nodes];
    const j = i + dir;
    if (j < 0 || j >= arr.length) return;
    [arr[i], arr[j]] = [arr[j], arr[i]];
    setDraft(arr);
  };

  if (me.data && !isTenantAdmin(me.data)) {
    return <div className="space-y-4"><PageHead page="P62" title="审批组策略" /><Notice msg={{ kind: "err", text: "仅租户管理员可配置审批流" }} /></div>;
  }

  return (
    <div className="space-y-4">
      <PageHead page="P62" title="审批组策略" desc="按单据类型配置审批节点（1–5 个，顺序执行）与时限；未配置的类型使用默认的单节点模板。" />
      <Notice msg={m.msg} />
      {flows.isError && <Notice msg={{ kind: "err", text: errMsg(flows.error, "审批流加载失败") }} />}
      <div className="flex gap-4 items-start">
        <div className={`${CARD} p-2 w-60 shrink-0 space-y-1`}>
          {BIZ.map(([k, label]) => {
            const f = flows.data?.data.find((x) => x.biz_type === k);
            return (
              <Button key={k} onClick={() => { setBiz(k); setDraft(null); }} className={`w-full text-left px-3 py-2 rounded text-sm ${k === biz ? "bg-primary text-white" : "hover:bg-secondary"}`}>
                <div>{label}</div>
                <div className={`text-xs ${k === biz ? "text-blue-100" : "text-gray-400"}`}>{f ? `已配置 · 版本 ${f.version} · ${f.nodes.length} 节点` : "默认模板（未配置）"}</div>
              </Button>
            );
          })}
        </div>
        <div className="flex-1 space-y-3 min-w-0">
          {nodes.map((n, i) => (
            <div key={i} className={`${CARD} p-4 text-sm space-y-2`}>
              <div className="flex items-center justify-between">
                <div className="font-medium">第 {i + 1} 节点 {i < nodes.length - 1 && <span className="text-gray-400 font-normal">→ 通过后进入下一节点</span>}</div>
                <div className="flex gap-1">
                  <Button className={BTN_PLAIN} disabled={i === 0} onClick={() => move(i, -1)} title="上移">↑</Button>
                  <Button className={BTN_PLAIN} disabled={i === nodes.length - 1} onClick={() => move(i, 1)} title="下移">↓</Button>
                  <Button className={BTN_PLAIN} disabled={nodes.length <= 1} onClick={() => setDraft(nodes.filter((_, j) => j !== i))}>删除节点</Button>
                </div>
              </div>
              <div className="flex flex-wrap gap-3 items-end">
                <label className="text-xs text-muted-foreground">审批人来源
                  <NativeSelect className={`${INPUT} block mt-1 w-48`} value={n.node_type} onChange={(e) => {
                    const t = e.target.value;
                    setNode(i, { node_type: t, resolver: t === "group_approval" ? { group_role: "group_approver", match_scope: "managed" } : t === "users_or" ? { users: [] } : { org_up_level: 1 } });
                  }}>
                    {Object.entries(NODE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </NativeSelect>
                </label>
                {n.node_type === "dept_manager" && (
                  <label className="text-xs text-muted-foreground">向上层级
                    <Input type="number" min={1} max={10} className={`${INPUT} block mt-1 w-20`} value={String(n.resolver.org_up_level ?? 1)} onChange={(e) => setResolver(i, "org_up_level", Number(e.target.value))} />
                  </label>
                )}
                {n.node_type === "users_or" && (
                  <label className="text-xs text-muted-foreground flex-1 min-w-48">指定人员（用户 ID，逗号分隔；须是本租户在职成员，任一人可审）
                    <Input className={`${INPUT} block mt-1 w-full`} value={(n.resolver.users as number[] | undefined)?.join(", ") ?? ""}
                      onChange={(e) => setResolver(i, "users", e.target.value.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean).map(Number).filter((x) => !Number.isNaN(x)))} />
                  </label>
                )}
                {n.node_type === "group_approval" && (
                  <>
                    <label className="text-xs text-muted-foreground">集团角色
                      <NativeSelect className={`${INPUT} block mt-1 w-40`} value={String(n.resolver.group_role ?? "group_approver")} onChange={(e) => setResolver(i, "group_role", e.target.value)}>
                        {GROUP_ROLES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                      </NativeSelect>
                    </label>
                    <label className="text-xs text-muted-foreground">解析策略
                      <NativeSelect className={`${INPUT} block mt-1 w-48`} value={String(n.resolver.match_scope ?? "managed")} onChange={(e) => setResolver(i, "match_scope", e.target.value)}>
                        {Object.entries(SCOPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                      </NativeSelect>
                    </label>
                    {n.resolver.match_scope === "fixed" && (
                      <label className="text-xs text-muted-foreground flex-1 min-w-48">指定集团成员（用户 ID，逗号分隔）
                        <Input className={`${INPUT} block mt-1 w-full`} value={String(n.resolver.fixed_users ?? "")} onChange={(e) => setResolver(i, "fixed_users", e.target.value.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean).map(Number))} />
                      </label>
                    )}
                  </>
                )}
                <label className="text-xs text-muted-foreground">时限（小时，留空 = 默认 48）
                  <Input type="number" min={1} max={720} className={`${INPUT} block mt-1 w-28`} value={n.sla_hours} onChange={(e) => setNode(i, { sla_hours: e.target.value })} />
                </label>
              </div>
              {n.node_type === "group_approval" && <div className="text-xs text-gray-400">独立企业（未接入集团）没有集团审批组：该节点解析不到审批人时按「解析失败 → 升级节点」兜底。</div>}
            </div>
          ))}
          <div className="flex gap-2 items-center">
            <Button className={BTN_PLAIN} disabled={nodes.length >= 5} onClick={() => setDraft([...nodes, blank()])}>添加节点</Button>
            <Button className={BTN} disabled={save.isPending || nodes.some((n) => n.node_type === "users_or" && !(n.resolver.users as number[] | undefined)?.length)
              || nodes.some((n) => n.node_type === "group_approval" && n.resolver.match_scope === "fixed" && !(n.resolver.fixed_users as number[] | undefined)?.length)}
              onClick={() => save.mutate()}>保存审批流</Button>
            {draft && <Badge tone="amber">有未保存的修改</Badge>}
          </div>
        </div>
      </div>
    </div>
  );
}
