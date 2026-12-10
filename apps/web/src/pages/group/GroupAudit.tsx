/** P63 跨租户审计日志（I7）：集团账户视角的跨租户动作——谁、何时、查了哪个租户的什么、做了什么裁决。
 * 集团视图访问、撞单申请与裁决、集团审批查看与裁决、成员/管辖变更均逐次留痕（双侧）。 */
import { NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { Badge, CARD, INPUT, Notice, PageHead, TD, TH, errMsg } from "../i7ui";
import { GroupGate } from "./GroupGate";

interface AuditRow { id: string; actor_id: string; actor_name: string; actor_type: number; action: string; target_type: string; target_id: string; detail: Record<string, unknown> | null; time: string }

const ACTION_LABELS: Record<string, string> = {
  "group.open": "开通集团账户", "group.invite.create": "生成邀请码", "group.join.accepted": "子公司接入集团",
  "group.member.add": "添加集团成员", "group.member.role": "变更集团角色", "group.member.scope": "变更管辖范围",
  "group.view.overview": "查看集团汇总", "group.view.browse": "浏览子公司数据", "group.view.ai_governance": "查看集团 AI 治理汇总",
  "collision.create": "发起撞单申请",
  "collision.decide": "撞单裁决", "collision.escalated": "撞单超时升级", "group.approval.view": "查看审批单据投影",
  "group.approval.decide": "集团审批裁决", "approval.group_authorized": "集团审批人获裁决授权",
};
const CATEGORIES = ["GROUP", "AI", "APPROVAL", "REPORT", "KB", "FILE"];

export default function GroupAudit() {
  const [category, setCategory] = useState("GROUP");
  const [action, setAction] = useState("");
  const rows = useQuery({ queryKey: ["group-audit", category], queryFn: () => api.get<AuditRow[]>(`/group/audit?category=${category}&page_size=300`) });
  const list = (rows.data?.data ?? []).filter((r) => !action || r.action === action);
  const actions = Array.from(new Set((rows.data?.data ?? []).map((r) => r.action)));

  return (
    <GroupGate>
      <div className="space-y-4">
        <PageHead page="P63" title="跨租户审计日志" desc="集团账户内发生的跨租户动作逐条留痕：视图访问、撞单、审批、成员与管辖变更。只读、不可删改。"
          right={<>
            <NativeSelect className={INPUT} value={category} onChange={(e) => { setCategory(e.target.value); setAction(""); }}>
              {CATEGORIES.map((c) => <option key={c} value={c}>{c === "GROUP" ? "集团（跨租户）" : c}</option>)}
            </NativeSelect>
            <NativeSelect className={INPUT} value={action} onChange={(e) => setAction(e.target.value)}>
              <option value="">全部动作</option>
              {actions.map((a) => <option key={a} value={a}>{ACTION_LABELS[a] ?? a}</option>)}
            </NativeSelect>
          </>} />
        {rows.isError && <Notice msg={{ kind: "err", text: errMsg(rows.error, "审计日志不可用") }} />}
        <div className={`${CARD} overflow-hidden`}>
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow><TableHead className={TH}>时间</TableHead><TableHead className={TH}>操作人</TableHead><TableHead className={TH}>动作</TableHead><TableHead className={TH}>对象</TableHead><TableHead className={TH}>详情</TableHead></TableRow>
            </TableHeader>
            <TableBody>
              {list.map((r) => (
                <TableRow key={r.id} className="border-t align-top hover:bg-secondary">
                  <TableCell className={`${TD} text-muted-foreground whitespace-nowrap`}>{fmtTime(r.time)}</TableCell>
                  <TableCell className={TD}>{r.actor_name}{r.actor_type === 4 && <Badge tone="gray">系统</Badge>}</TableCell>
                  <TableCell className={TD}>{ACTION_LABELS[r.action] ?? r.action}{!ACTION_LABELS[r.action] && <span className="text-xs text-gray-400 ml-1">{r.action}</span>}</TableCell>
                  <TableCell className={`${TD} text-muted-foreground`}>{r.target_type}{r.target_id ? ` · ${r.target_id}` : ""}</TableCell>
                  <TableCell className={`${TD} text-xs text-muted-foreground font-mono max-w-md break-all`}>{r.detail ? JSON.stringify(r.detail) : "-"}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {rows.isSuccess && !list.length && <div className="p-8 text-sm text-gray-400 text-center">没有符合条件的记录</div>}
        </div>
      </div>
    </GroupGate>
  );
}
