/** P56 集团审批待办（I7，TECH §8 通道 2）：集团审批人处理管辖范围内各子公司指向自己的待办。
 *
 * 单据只以**只读投影**呈现（按单据类型出白名单字段，附件不提供下载）；裁决授权在数据库函数内校验
 * （持有待办 + 发起租户在管辖内），通过后才在发起租户内执行既有审批写入——不放宽任何数据隔离策略。 */
import { Button, Table, TableBody, TableCell, TableHead, TableHeader, TableRow, Textarea } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { isGroupManager, useMe } from "../../hooks/useMe";
import { fmtTime } from "@/i18n";
import { Badge, BTN, BTN_PLAIN, CARD, Empty, Notice, PageHead, TD, TH, WideModal, money, useMsg } from "../i7ui";
import { GroupGate } from "./GroupGate";

interface Todo {
  task_id: string; instance_id: string; biz_tenant_id: string; biz_tenant_name: string; biz_type: string; biz_type_label: string;
  biz_id: string; seq: number; overdue: boolean; due_at: string; source_tenant_id: string; time: string;
}
interface Projection {
  instance_id: string; biz_tenant_id: string; biz_type: string; biz_id: string; status: number; current_seq: number;
  submitted_at: string; submitter_name: string; document: Record<string, unknown>; attachments: string;
}

const DOC_LABELS: Record<string, string> = {
  name: "名称", money: "金额", sign_date: "签订日期", lifecycle_status: "履约状态", check_status: "审核状态", customer_id: "客户",
  opp_id: "商机", contract_id: "合同", return_time: "应回款日期", period: "周期", dimension: "维度", amount: "目标值", owner_type: "归属类型", owner_id: "归属对象",
};
const DIM: Record<string, string> = { 1: "合同额", 2: "回款额", 3: "新增立项数" };

export default function GroupApprovals() {
  const qc = useQueryClient();
  const m = useMsg();
  const [openId, setOpenId] = useState("");
  const [comment, setComment] = useState("");

  const me = useMe();
  const allowed = !!me.data && isGroupManager(me.data);  // 无数据权限时不发请求（守卫只控制呈现）
  const todo = useQuery({ queryKey: ["group-approvals-todo"], queryFn: () => api.get<Todo[]>("/group/approvals/todo"), enabled: allowed });
  const proj = useQuery({ queryKey: ["group-approval", openId], queryFn: () => api.get<Projection>(`/group/approvals/${openId}`), enabled: !!openId && allowed });
  const decide = useMutation({
    mutationFn: (vars: { id: string; decision: "approve" | "reject" }) => api.post<{ status: number }>(`/group/approvals/${vars.id}/decide`, {
      decision: vars.decision, comment: comment || null,
    }),
    onSuccess: (d) => {
      // approval_instance.status：0 进行中（已推进到下一节点）/ 1 通过（终审，业务结果已回写发起子公司）/ 2 拒绝
      m.ok(d.data.status === 1 ? "审批通过：流程已走完，业务结果已回写发起子公司"
        : d.data.status === 0 ? "已通过：审批流推进到下一节点" : d.data.status === 2 ? "已拒绝" : "已处理");
      setOpenId(""); setComment("");
      void qc.invalidateQueries({ queryKey: ["group-approvals-todo"] });
    },
    onError: (e) => m.err(e, "裁决失败"),
  });

  const p = proj.data?.data;
  return (
    <GroupGate roles={["manager"]}>
      <div className="space-y-4">
        <PageHead page="P56" title="集团审批待办" desc="只读投影：按单据类型出白名单字段，附件不提供下载。通过/拒绝都会在发起子公司与集团账户双侧留痕。" />
        <Notice msg={m.msg} />
        <div className={`${CARD} overflow-hidden`}>
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow><TableHead className={TH}>来源子公司</TableHead><TableHead className={TH}>单据类型</TableHead><TableHead className={TH}>节点</TableHead><TableHead className={TH}>时限</TableHead><TableHead className={TH}>到达时间</TableHead><TableHead className={TH}>操作</TableHead></TableRow>
            </TableHeader>
            <TableBody>
              {(todo.data?.data ?? []).map((t) => (
                <TableRow key={t.task_id} className="border-t hover:bg-secondary">
                  <TableCell className={`${TD} font-medium`}>{t.biz_tenant_name}</TableCell>
                  <TableCell className={TD}>{t.biz_type_label}</TableCell>
                  <TableCell className={`${TD} text-muted-foreground`}>第 {t.seq} 节点</TableCell>
                  <TableCell className={TD}>{t.overdue ? <Badge tone="red">已超时</Badge> : <span className="text-muted-foreground">{fmtTime(t.due_at)}</span>}</TableCell>
                  <TableCell className={`${TD} text-muted-foreground`}>{fmtTime(t.time)}</TableCell>
                  <TableCell className={TD}><Button className={BTN_PLAIN} onClick={() => { setOpenId(t.instance_id); setComment(""); }}>处理</Button></TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {todo.isSuccess && !todo.data.data.length && <Empty text="没有待你处理的集团审批" />}
        </div>
      </div>

      {openId && p && (
        <WideModal title={`审批 · ${p.biz_type === "target_review" ? "目标审核" : p.biz_type} · 来自 ${todo.data?.data.find((t) => t.instance_id === openId)?.biz_tenant_name ?? ""}`} onClose={() => setOpenId("")}>
          <div className="text-xs text-muted-foreground">提交人 {p.submitter_name} · {fmtTime(p.submitted_at)} · 当前第 {p.current_seq} 节点 · 附件：{p.attachments === "forbidden" ? "跨租户不提供下载" : "-"}</div>
          <Table className="w-full text-sm">
            <TableBody>
              {Object.entries(p.document).map(([k, v]) => (
                <TableRow key={k} className="border-t">
                  <TableCell className={`${TD} text-muted-foreground w-32`}>{DOC_LABELS[k] ?? k}</TableCell>
                  <TableCell className={TD}>{k === "dimension" ? DIM[Number(v)] ?? String(v) : k === "money" || k === "amount" ? `${money(String(v))} 元` : String(v)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <Textarea className="border rounded px-2 py-1.5 text-sm w-full" rows={2} placeholder="审批意见（拒绝时建议填写理由）" value={comment} onChange={(e) => setComment(e.target.value)} />
          <Notice msg={m.msg} />
          <div className="flex justify-end gap-2">
            <Button className={BTN_PLAIN} onClick={() => setOpenId("")}>取消</Button>
            <Button className="border border-destructive/40 text-destructive rounded px-3 py-1.5 text-sm hover:bg-red-50 disabled:opacity-50" disabled={decide.isPending}
              onClick={() => decide.mutate({ id: openId, decision: "reject" })}>拒绝</Button>
            <Button className={BTN} disabled={decide.isPending} onClick={() => decide.mutate({ id: openId, decision: "approve" })}>通过</Button>
          </div>
        </WideModal>
      )}
    </GroupGate>
  );
}
