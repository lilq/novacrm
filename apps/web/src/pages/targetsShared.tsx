/** 目标/绩效共用：目标树节点的类型、标签与展平（P23 目标树 / P24 达成看板 / P59 集团目标共用）。 */
import { TableCell as UiTableCell } from "@/components/ui/table";
import type { ReactNode } from "react";
import { Badge } from "./i7ui";

export const DIMENSIONS: Record<number, string> = { 1: "合同额", 2: "回款额", 3: "新增立项数" };
export const OWNER_TYPES: Record<number, string> = { 1: "集团", 2: "子公司", 3: "事业部", 4: "部门", 5: "个人" };
export const TARGET_STATUS: Record<number, [string, "gray" | "blue" | "green" | "red"]> = {
  0: ["草稿", "gray"], 1: ["审批中", "blue"], 2: ["生效", "green"], 3: ["已驳回", "red"],
};

export interface TargetNode {
  id: string;
  parent_target_id: string | null;
  owner_type: number;
  owner_type_label: string;
  owner_id: string;
  owner_name: string;
  target_tenant_id: string | null;
  readonly: boolean;
  period: string;
  dimension: number;
  dimension_label: string;
  amount: string;
  status: number;
  status_label: string;
  children_sum: string;
  children_count: number;
  actual: string | null;
  achievement_rate: number | null;
  gap: string | null;
  note: string | null;
  approval_instance_id: string | null;
}

/** 服务端返回平铺列表（带 parent_target_id）：按父子关系排出层次，便于表格缩进展示。 */
export function flattenTree(rows: TargetNode[]): (TargetNode & { depth: number })[] {
  const byParent = new Map<string | null, TargetNode[]>();
  rows.forEach((r) => byParent.set(r.parent_target_id, [...(byParent.get(r.parent_target_id) ?? []), r]));
  const out: (TargetNode & { depth: number })[] = [];
  const walk = (parent: string | null, depth: number) => (byParent.get(parent) ?? []).forEach((r) => { out.push({ ...r, depth }); walk(r.id, depth + 1); });
  walk(null, 0);
  // 父节点不在本列表内的（如被裁剪掉的上级）也补在末尾，避免行丢失
  const seen = new Set(out.map((r) => r.id));
  rows.filter((r) => !seen.has(r.id)).forEach((r) => out.push({ ...r, depth: 0 }));
  return out;
}

/** 达成率条：达成率是百分数（服务端已 ×100）；超额时进度条封顶、数字如实显示。 */
export function RateBar({ rate }: { rate: number | null }) {
  if (rate === null) return <span className="text-gray-400">-</span>;
  const w = Math.min(100, Math.max(0, rate));
  return (
    <div className="flex items-center gap-2 min-w-40">
      <div className="flex-1 h-2 bg-secondary rounded overflow-hidden">
        <div className={`h-full ${rate >= 100 ? "bg-green-500" : rate >= 60 ? "bg-blue-500" : "bg-amber-500"}`} style={{ width: `${w}%` }} />
      </div>
      <span className="text-sm w-16 text-right">{rate.toFixed(1)}%</span>
    </div>
  );
}

export function StatusBadge({ status, label }: { status: number; label?: string }) {
  const st = TARGET_STATUS[status] ?? [label ?? String(status), "gray"];
  return <Badge tone={st[1]}>{label ?? st[0]}</Badge>;
}

export function TableCell({ children, muted }: { children: ReactNode; muted?: boolean }) {
  return <UiTableCell className={muted ? "text-muted-foreground" : ""}>{children}</UiTableCell>;
}
