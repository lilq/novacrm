/** P60 撞单仲裁（I7，PRD §3.3）：集团管理人员/账户管理员裁决子公司间的撞单申请。
 *
 * 裁决由**人工作出**（global_forbidden：AI 连 Plan 都不能产生）；须申请双方所在子公司均在裁决人的管辖范围内。
 * 超过 SLA 未裁决的申请由调度器自动升级并留痕。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow, Textarea } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { isGroupAdmin, isGroupManager, useMe } from "../../hooks/useMe";
import { fmtTime } from "@/i18n";
import { Badge, BTN, BTN_PLAIN, CARD, Empty, Notice, PageHead, TD, TH, WideModal, useMsg } from "../i7ui";
import { GroupGate } from "./GroupGate";

interface Collision {
  id: string; requester_tenant_id: string; requester_tenant_name: string; target_tenant_id: string; target_tenant_name: string;
  project_name: string; tender_code: string | null; reason: string | null; urgent: boolean; status: number; status_label: string;
  decision_note: string | null; arbiter_name: string | null; sla_due_at: string; escalated_at: string | null; decided_at: string | null;
  sla_hours_left: number | null; time: string;
}

const DECISIONS: { v: number; label: string; desc: string }[] = [
  { v: 1, label: "归申请方", desc: "申请方继续跟进；被申请方的商机按「失标 / 竞对原因」由系统关闭" },
  { v: 2, label: "归原跟进方", desc: "被申请方继续跟进；申请方的商机按「失标 / 竞对原因」由系统关闭" },
  { v: 3, label: "允许并存", desc: "双方均可继续跟进（如联合体投标），待仲裁状态解除" },
];

export default function GroupCollisions() {
  const qc = useQueryClient();
  const m = useMsg();
  const [status, setStatus] = useState<number | "">("");
  const [cur, setCur] = useState<Collision | null>(null);
  const [decision, setDecision] = useState(2);
  const [note, setNote] = useState("");

  const me = useMe();
  const allowed = !!me.data && (isGroupAdmin(me.data) || isGroupManager(me.data));  // 无权限时不发请求（守卫只控制呈现）
  const list = useQuery({ queryKey: ["group-collisions", status], queryFn: () => api.get<Collision[]>(`/group/collisions${status === "" ? "" : `?status=${status}`}`), enabled: allowed });
  const decide = useMutation({
    mutationFn: () => api.post<{ label: string }>(`/group/collisions/${cur!.id}/decide`, { decision, note: note || null }),
    onSuccess: (d) => { m.ok(`已裁决：${d.data.label}。双方子公司与集团账户均已留痕`); setCur(null); setNote(""); void qc.invalidateQueries({ queryKey: ["group-collisions"] }); },
    onError: (e) => m.err(e, "裁决失败"),
  });

  return (
    <GroupGate roles={["admin", "manager"]}>
      <div className="space-y-4">
        <PageHead page="P60" title="撞单仲裁" desc="只有申请双方所在子公司都在你的管辖范围内时才能裁决；裁决由人工作出，AI 不参与。"
          right={<NativeSelect className="border rounded px-2 py-1.5 text-sm" value={status} onChange={(e) => setStatus(e.target.value === "" ? "" : Number(e.target.value))}>
            <option value="">全部</option><option value={0}>待仲裁</option><option value={1}>已裁决 · 归申请方</option>
            <option value={2}>已裁决 · 归原跟进方</option><option value={3}>已裁决 · 允许并存</option>
          </NativeSelect>} />
        <Notice msg={m.msg} />
        <div className={`${CARD} overflow-hidden`}>
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow><TableHead className={TH}>项目</TableHead><TableHead className={TH}>申请方</TableHead><TableHead className={TH}>被申请方</TableHead><TableHead className={TH}>状态</TableHead><TableHead className={TH}>SLA</TableHead><TableHead className={TH}>裁决</TableHead></TableRow>
            </TableHeader>
            <TableBody>
              {(list.data?.data ?? []).map((c) => {
                const overdue = c.status === 0 && c.sla_hours_left !== null && c.sla_hours_left <= 0;
                return (
                  <TableRow key={c.id} className="border-t hover:bg-secondary">
                    <TableCell className={`${TD} font-medium`}>{c.project_name}{c.tender_code && <span className="text-xs text-gray-400 ml-1">{c.tender_code}</span>}
                      <div className="text-xs text-gray-400">{c.reason ?? ""}</div></TableCell>
                    <TableCell className={TD}>{c.requester_tenant_name}</TableCell>
                    <TableCell className={TD}>{c.target_tenant_name}</TableCell>
                    <TableCell className={TD}><Badge tone={c.status === 0 ? "amber" : "green"}>{c.status_label}</Badge>{c.urgent && <Badge tone="red">加急</Badge>}{c.escalated_at && <Badge tone="red">已升级</Badge>}</TableCell>
                    <TableCell className={`${TD} ${overdue ? "text-destructive font-medium" : "text-muted-foreground"}`}>
                      {c.status === 0 ? (c.sla_hours_left !== null ? `剩 ${Math.max(0, c.sla_hours_left).toFixed(1)} 小时` : "-") : `裁决于 ${fmtTime(c.decided_at)}`}
                    </TableCell>
                    <TableCell className={TD}>
                      {c.status === 0 ? <Button className={BTN_PLAIN} onClick={() => { setCur(c); setDecision(2); setNote(""); }}>裁决</Button>
                        : <span className="text-muted-foreground">{c.decision_note ?? "-"}{c.arbiter_name ? `（${c.arbiter_name}）` : ""}</span>}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
          {list.isSuccess && !list.data.data.length && <Empty text="没有符合条件的撞单申请" />}
        </div>
      </div>

      {cur && (
        <WideModal title={`裁决：${cur.project_name}`} onClose={() => setCur(null)}>
          <div className="text-sm text-muted-foreground">申请方 <b>{cur.requester_tenant_name}</b> · 被申请方 <b>{cur.target_tenant_name}</b>{cur.reason && ` · 理由：${cur.reason}`}</div>
          <div className="space-y-2">
            {DECISIONS.map((d) => (
              <label key={d.v} className={`flex gap-2 items-start border rounded p-2 text-sm cursor-pointer ${decision === d.v ? "border-blue-500 bg-blue-50" : "hover:bg-secondary"}`}>
                <Input type="radio" name="decision" className="mt-1" checked={decision === d.v} onChange={() => setDecision(d.v)} />
                <span><b>{d.label}</b><div className="text-xs text-muted-foreground">{d.desc}</div></span>
              </label>
            ))}
          </div>
          <Textarea className="border rounded px-2 py-1.5 text-sm w-full" rows={3} placeholder="裁决说明（双侧留痕）" value={note} onChange={(e) => setNote(e.target.value)} />
          <Notice msg={m.msg} />
          <div className="flex justify-end gap-2">
            <Button className={BTN_PLAIN} onClick={() => setCur(null)}>取消</Button>
            <Button className={BTN} disabled={decide.isPending} onClick={() => decide.mutate()}>作出裁决</Button>
          </div>
        </WideModal>
      )}
    </GroupGate>
  );
}
