/** P14 撞单申请（I7，PRD §3.3 第三通道）：集团内跨子公司项目查重与仲裁申请。
 *
 * 查重只在**同一集团的子公司之间**比对，返回脱敏摘要（对方看不到金额、客户、负责人）；命中后发起仲裁，
 * 裁决前双方商机的投标申请均被冻结。裁决由集团管理人员人工作出（AI 连 Plan 都不能产生）。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow, Textarea } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { Badge, BTN, BTN_PLAIN, CARD, INPUT, Notice, PageHead, TD, TH, WideModal, errMsg, useMsg } from "./i7ui";

interface Hit { target_tenant_id: string; target_opp_id: string; tenant_name: string; project_name_mask: string; stage_code: string; hit_by: string }
interface MyRequest {
  id: string; my_role: string; my_opp_id: string; peer_tenant_id: string; peer_tenant_name: string; peer_opp_id: string;
  project_name: string; tender_code: string | null; reason: string | null; urgent: boolean; status: number;
  decision_note: string | null; sla_due_at: string; escalated_at: string | null; decided_at: string | null; created_at: string;
}
interface Opp { id: string; project_name: string }

const HIT_BY: Record<string, string> = { name: "项目名相似", code: "招标编号相同" };
const ROLE: Record<string, string> = { requester: "申请方", target: "被申请方" };
const STATUS: Record<number, [string, "gray" | "blue" | "green" | "amber"]> = {
  0: ["待仲裁", "amber"], 1: ["已裁决 · 归申请方", "green"], 2: ["已裁决 · 归原跟进方", "green"], 3: ["已裁决 · 允许并存", "green"],
};

export default function Collisions() {
  const qc = useQueryClient();
  const m = useMsg();
  const [form, setForm] = useState({ project_name: "", tender_code: "" });
  const [hit, setHit] = useState<Hit | null>(null);
  const [req, setReq] = useState({ opp_id: "", reason: "" });
  const [oppKw, setOppKw] = useState("");

  const group = useQuery({ queryKey: ["group-mine"], queryFn: () => api.get<{ group_tenant_id: string; group_name: string } | null>("/group/mine"), retry: false });
  const mine = useQuery({ queryKey: ["collisions-mine"], queryFn: () => api.get<MyRequest[]>("/collisions/requests") });
  const check = useMutation({
    mutationFn: () => api.post<{ hits: Hit[]; hit: boolean }>("/collisions/check", {
      project_name: form.project_name || null, tender_code: form.tender_code || null,
    }),
    onError: (e) => m.err(e, "查重失败"),
  });
  const opps = useQuery({
    queryKey: ["opps", oppKw],
    queryFn: () => api.get<Opp[]>(`/opportunities?keyword=${encodeURIComponent(oppKw)}&page_size=200`),
    enabled: !!hit,
  });
  const create = useMutation({
    mutationFn: () => api.post("/collisions/requests", {
      opp_id: req.opp_id, target_tenant_id: hit!.target_tenant_id, target_opp_id: hit!.target_opp_id,
      reason: req.reason || null,
    }),
    onSuccess: () => {
      m.ok("仲裁申请已提交：裁决前双方商机的投标申请均不可提交，结果由集团管理人员裁决");
      setHit(null);
      setReq({ opp_id: "", reason: "" });
      void qc.invalidateQueries({ queryKey: ["collisions-mine"] });
    },
    onError: (e) => m.err(e, "提交失败"),
  });

  const hits = check.data?.data?.hits ?? [];
  const joined = !!group.data?.data;
  return (
    <div className="space-y-4">
      <PageHead page="P14" title="撞单申请" desc="同一集团内多家子公司跟进同一项目时，由集团管理人员人工裁决归属。查重结果为脱敏摘要。" />
      {!hit && <Notice msg={m.msg} />}  {/* 申请弹窗打开时回执只显示在弹窗内，避免同一条提示前后各出现一次 */}
      {group.isError && <Notice msg={{ kind: "err", text: errMsg(group.error, "集团功能不可用") }} />}
      {group.isSuccess && !joined && (
        <Notice msg={{ kind: "err", text: "本企业尚未接入集团——集团查重只在同一集团的子公司之间进行。请先在集团工作台接入。" }} />
      )}
      <div className={`${CARD} p-3 flex flex-wrap gap-2 items-end text-sm`}>
        <Input className={`${INPUT} w-64`} placeholder="项目名称" value={form.project_name} onChange={(e) => setForm({ ...form, project_name: e.target.value })} />
        <Input className={`${INPUT} w-52`} placeholder="招标编号（精确匹配）" value={form.tender_code} onChange={(e) => setForm({ ...form, tender_code: e.target.value })} />
        <Button className={BTN} disabled={(!form.project_name && !form.tender_code) || !joined || check.isPending} onClick={() => check.mutate()}>
          {check.isPending ? "查重中…" : "集团查重"}
        </Button>
        {!joined && <Link to="/group" className="text-primary underline ml-2">前往集团工作台</Link>}
      </div>
      {check.isSuccess && (
        <div className={`${CARD} overflow-hidden`}>
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow><TableHead className={TH}>对方子公司</TableHead><TableHead className={TH}>项目（脱敏）</TableHead><TableHead className={TH}>阶段</TableHead><TableHead className={TH}>命中依据</TableHead><TableHead className={TH}>操作</TableHead></TableRow>
            </TableHeader>
            <TableBody>
              {hits.map((h) => (
                <TableRow key={h.target_opp_id} className="border-t">
                  <TableCell className={TD}>{h.tenant_name}</TableCell>
                  <TableCell className={TD}>{h.project_name_mask}</TableCell>
                  <TableCell className={TD}>{h.stage_code}</TableCell>
                  <TableCell className={TD}><Badge tone="amber">{HIT_BY[h.hit_by] ?? h.hit_by}</Badge></TableCell>
                  <TableCell className={TD}><Button className={BTN_PLAIN} onClick={() => setHit(h)}>申请仲裁</Button></TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {!hits.length && <div className="p-8 text-sm text-gray-400 text-center">{check.data?.data?.hit === false && "集团内没有重复跟进的项目"}</div>}
        </div>
      )}

      <div className={`${CARD} overflow-hidden`}>
        <div className="px-4 py-3 text-sm font-medium border-b">我发起的 / 涉及我的仲裁申请</div>
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow>
              <TableHead className={TH}>项目</TableHead><TableHead className={TH}>我的角色</TableHead><TableHead className={TH}>对方子公司</TableHead><TableHead className={TH}>状态</TableHead>
              <TableHead className={TH}>裁决说明</TableHead><TableHead className={TH}>SLA 截止</TableHead><TableHead className={TH}>申请时间</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {(mine.data?.data ?? []).map((r) => {
              const st = STATUS[r.status] ?? ["未知", "gray"];
              return (
                <TableRow key={r.id} className="border-t">
                  <TableCell className={`${TD} font-medium`}>{r.project_name}{r.tender_code && <span className="text-xs text-gray-400 ml-1">{r.tender_code}</span>}</TableCell>
                  <TableCell className={TD}>{ROLE[r.my_role] ?? r.my_role}</TableCell>
                  <TableCell className={TD}>{r.peer_tenant_name}</TableCell>
                  <TableCell className={TD}><Badge tone={st[1]}>{st[0]}</Badge>{r.escalated_at && <Badge tone="red">已升级</Badge>}</TableCell>
                  <TableCell className={`${TD} text-muted-foreground`}>{r.decision_note ?? r.reason ?? "-"}</TableCell>
                  <TableCell className={`${TD} ${r.status === 0 && new Date(r.sla_due_at) < new Date() ? "text-destructive" : "text-muted-foreground"}`}>{fmtTime(r.sla_due_at)}</TableCell>
                  <TableCell className={`${TD} text-muted-foreground`}>{fmtTime(r.created_at)}</TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
        {mine.isSuccess && !mine.data.data.length && <div className="p-8 text-sm text-gray-400 text-center">暂无仲裁申请</div>}
      </div>

      {hit && (
        <WideModal title={`申请仲裁：${hit.tenant_name} · ${hit.project_name_mask}`} onClose={() => setHit(null)}>
          <Notice msg={m.msg} />
          <div className="text-xs text-muted-foreground">选择我方跟进该项目的商机。提交后双方商机进入「待仲裁」，裁决前均不可提交投标申请。</div>
          <Input className={`${INPUT} w-full`} placeholder="按项目名筛选我的商机" value={oppKw} onChange={(e) => setOppKw(e.target.value)} />
          <NativeSelect className={`${INPUT} w-full`} value={req.opp_id} onChange={(e) => setReq({ ...req, opp_id: e.target.value })}>
            <option value="">选择我方商机 *</option>
            {(opps.data?.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.project_name}</option>)}
          </NativeSelect>
          <Textarea className={`${INPUT} w-full`} rows={3} placeholder="申请理由（同一招标项目的依据）" value={req.reason} onChange={(e) => setReq({ ...req, reason: e.target.value })} />
          <div className="flex justify-end gap-2">
            <Button className={BTN_PLAIN} onClick={() => setHit(null)}>取消</Button>
            <Button className={BTN} disabled={!req.opp_id || create.isPending} onClick={() => create.mutate()}>提交申请</Button>
          </div>
        </WideModal>
      )}
    </div>
  );
}
