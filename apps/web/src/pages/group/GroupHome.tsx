/** P55 集团工作台（I7，OPS §2.2）：两种上下文同一个入口。
 *
 * - 子公司上下文：接入集团（凭集团发来的一次性邀请码）/ 租户管理员开通集团账户；
 * - 集团账户上下文：子公司清单、审批与仲裁待办入口、集团汇总（仅管理/审批人员在管辖范围内可见），
 *   账户管理员可生成邀请码。 */
import { Button, Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { useAuthStore } from "@/stores/auth";
import { GROUP_ROLE_LABELS, isGroupAdmin, isGroupManager, isTenantAdmin, useMe } from "../../hooks/useMe";
import { Badge, BTN, BTN_PLAIN, CARD, INPUT, Notice, PageHead, TD, TH, errMsg, money, useMsg } from "../i7ui";

interface Subsidiary { tenant_id: string; name: string; status: number; joined_at: string }
interface Overview {
  tenants: { tenant_id: string; name: string }[];
  funnel: { tenant_id: string; tenant_name: string; stage_code: string; n: number; amount: number }[];
  ends: { tenant_id: string; end_type: number; n: number; amount: number }[];
  performance: { tenant_id: string; tenant_name: string; owner_name: string; total: number; won: number; won_amount: number }[];
  leads: { tenant_id: string; n: number }[];
  customers: { tenant_id: string; n: number }[];
  empty_reason?: string;
}

export default function GroupHome() {
  const me = useMe();
  const m = useMsg();
  const qc = useQueryClient();
  const { tenants, tenantId, logout } = useAuthStore();
  const [code, setCode] = useState("");
  const [openName, setOpenName] = useState("");
  const [invite, setInvite] = useState<{ invite_code: string; expires_in_h: number } | null>(null);

  const mine = useQuery({ queryKey: ["group-mine"], queryFn: () => api.get<{ group_tenant_id: string; group_name: string } | null>("/group/mine"), retry: false });
  const subs = useQuery({ queryKey: ["group-subsidiaries"], queryFn: () => api.get<Subsidiary[]>("/group/subsidiaries"), enabled: !!me.data?.is_group });
  const overview = useQuery({ queryKey: ["group-overview"], queryFn: () => api.get<Overview>("/group/overview"), enabled: !!me.data && isGroupManager(me.data) });
  const todo = useQuery({ queryKey: ["group-approvals-todo"], queryFn: () => api.get<unknown[]>("/group/approvals/todo"), enabled: !!me.data && isGroupManager(me.data) });
  const collisions = useQuery({ queryKey: ["group-collisions", 0], queryFn: () => api.get<unknown[]>("/group/collisions?status=0"),
    enabled: !!me.data && (isGroupManager(me.data) || isGroupAdmin(me.data)) });

  const join = useMutation({
    mutationFn: () => api.post("/group/join", { code: code.trim() }),
    onSuccess: () => { m.ok("已接入集团：现在可以在「撞单申请」做集团内查重"); setCode(""); void qc.invalidateQueries({ queryKey: ["group-mine"] }); },
    onError: (e) => m.err(e, "接入失败"),
  });
  const open = useMutation({
    mutationFn: () => api.post<{ group_tenant_id: string; group_name: string }>("/group/open", { name: openName.trim() }),
    onSuccess: () => { m.ok("集团账户已开通，你是集团账户管理员。请重新登录，在租户切换中进入集团账户。"); setOpenName(""); },
    onError: (e) => m.err(e, "开通失败"),
  });
  const makeInvite = useMutation({
    mutationFn: () => api.post<{ invite_code: string; expires_in_h: number }>("/group/invites"),
    onSuccess: (d) => setInvite(d.data),
    onError: (e) => m.err(e, "生成邀请码失败"),
  });

  const isGroup = !!me.data?.is_group;
  const cur = tenants.find((t) => String(t.id) === String(tenantId));
  const hasGroupTenant = !!me.data && tenants.some((t) => t.type === 2);
  const ov = overview.data?.data;

  if (!isGroup) {
    return (
      <div className="space-y-4 max-w-3xl">
        <PageHead page="P55" title="集团工作台" desc="集团账户用于统一管理多家子公司：集团查重与撞单仲裁、跨子公司审批、只读汇总视图、集团目标分解。" />
        <Notice msg={m.msg} />
        {mine.isError && <Notice msg={{ kind: "err", text: errMsg(mine.error, "集团功能不可用") }} />}
        {mine.data?.data ? (
          <div className={`${CARD} p-4 text-sm space-y-2`}>
            <div className="font-medium">本企业已接入集团：<b>{mine.data.data.group_name}</b></div>
            <div className="text-muted-foreground">
              {hasGroupTenant
                ? "你同时持有该集团账户的身份：右上角切换到集团租户即可进入集团工作台。"
                : "如需以集团管理人员身份登录，请联系集团账户管理员为你开通集团成员身份。"}
            </div>
            <Link to="/collisions" className="text-primary underline">前往撞单申请（集团内查重）</Link>
          </div>
        ) : (
          <div className={`${CARD} p-4 text-sm space-y-2`}>
            <div className="font-medium">接入集团</div>
            <div className="text-muted-foreground">输入集团账户管理员发来的一次性邀请码（72 小时有效）。一个企业只属于一个集团。</div>
            <div className="flex gap-2">
              <Input className={`${INPUT} w-64`} placeholder="邀请码" value={code} onChange={(e) => setCode(e.target.value)} />
              <Button className={BTN} disabled={code.trim().length < 4 || join.isPending} onClick={() => join.mutate()}>接入</Button>
            </div>
          </div>
        )}
        {me.data && isTenantAdmin(me.data) && !mine.data?.data && (
          <div className={`${CARD} p-4 text-sm space-y-2`}>
            <div className="font-medium">开通集团账户</div>
            <div className="text-muted-foreground">由租户管理员发起；发起人成为集团账户管理员。开通后重新登录即可在租户切换中看到集团账户。</div>
            <div className="flex gap-2">
              <Input className={`${INPUT} w-64`} placeholder="集团名称（2–64 字）" value={openName} onChange={(e) => setOpenName(e.target.value)} />
              <Button className={BTN} disabled={openName.trim().length < 2 || open.isPending} onClick={() => open.mutate()}>开通</Button>
            </div>
            {open.isSuccess && <Button className={BTN_PLAIN} onClick={() => { logout(); window.location.href = "/login"; }}>重新登录</Button>}
          </div>
        )}
      </div>
    );
  }

  const sum = (rows: { n: number }[]) => rows.reduce((s, r) => s + (r.n || 0), 0);
  const won = (ov?.ends ?? []).filter((e) => e.end_type === 1);
  return (
    <div className="space-y-4">
      <PageHead page="P55" title="集团工作台" desc={cur?.name}
        right={isGroupAdmin(me.data!) && <Button className={BTN} disabled={makeInvite.isPending} onClick={() => makeInvite.mutate()}>生成子公司邀请码</Button>} />
      <Notice msg={m.msg} />
      <div className="flex gap-2 text-sm">
        {me.data!.group_roles.map((r) => <Badge key={r} tone="blue">{GROUP_ROLE_LABELS[r] ?? r}</Badge>)}
        {me.data!.managed_tenant_ids.length > 0 && <span className="text-muted-foreground">管辖 {me.data!.managed_tenant_ids.length} 家子公司</span>}
      </div>
      {invite && (
        <Notice msg={{ kind: "ok", text: `邀请码 ${invite.invite_code}（${invite.expires_in_h} 小时内有效，仅显示这一次）——请发给子公司管理员，由其在「集团工作台」接入。` }} />
      )}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Link to="/group/members" className={`${CARD} p-4 hover:shadow-md`}>
          <div className="text-xs text-muted-foreground">已接入子公司</div>
          <div className="text-2xl font-semibold">{subs.data?.data.length ?? "-"}</div>
        </Link>
        {isGroupManager(me.data!) && (
          <>
            <Link to="/group/approvals" className={`${CARD} p-4 hover:shadow-md`}>
              <div className="text-xs text-muted-foreground">待我审批</div>
              <div className="text-2xl font-semibold">{todo.data?.data.length ?? "-"}</div>
            </Link>
            <Link to="/group/collisions" className={`${CARD} p-4 hover:shadow-md`}>
              <div className="text-xs text-muted-foreground">待仲裁撞单</div>
              <div className="text-2xl font-semibold">{collisions.data?.data.length ?? "-"}</div>
            </Link>
            <Link to="/group/reports" className={`${CARD} p-4 hover:shadow-md`}>
              <div className="text-xs text-muted-foreground">管辖内项目</div>
              <div className="text-2xl font-semibold">{ov ? sum(ov.funnel) : "-"}</div>
            </Link>
          </>
        )}
      </div>
      {isGroupManager(me.data!) && ov && (
        <div className={`${CARD} p-4 text-sm`}>
          <div className="font-medium mb-2">管辖范围概况（只出汇总，不下钻客户/项目明细）</div>
          {ov.empty_reason ? <div className="text-muted-foreground">{ov.empty_reason}</div> : (
            <div className="flex flex-wrap gap-6">
              <span>项目 <b>{sum(ov.funnel)}</b></span>
              <span>中标 <b>{sum(won)}</b> / 中标金额 <b>{money(won.reduce((s, e) => s + (e.amount || 0), 0))}</b> 元</span>
              <span>线索 <b>{sum(ov.leads)}</b></span>
              <span>客户 <b>{sum(ov.customers)}</b></span>
            </div>
          )}
          <Link to="/group/reports" className="text-primary underline ml-2">集团视图报表</Link>
        </div>
      )}
      <div className={`${CARD} overflow-hidden`}>
        <div className="px-4 py-3 text-sm font-medium border-b">子公司</div>
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground"><TableRow><TableHead className={TH}>子公司</TableHead><TableHead className={TH}>状态</TableHead><TableHead className={TH}>接入时间</TableHead></TableRow></TableHeader>
          <TableBody>
            {(subs.data?.data ?? []).map((s) => (
              <TableRow key={s.tenant_id} className="border-t">
                <TableCell className={`${TD} font-medium`}>{s.name}</TableCell>
                <TableCell className={TD}><Badge tone={s.status === 0 ? "green" : "amber"}>{s.status === 0 ? "正常" : `状态 ${s.status}`}</Badge></TableCell>
                <TableCell className={`${TD} text-muted-foreground`}>{fmtTime(s.joined_at)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {subs.isSuccess && !subs.data.data.length && <div className="p-8 text-sm text-gray-400 text-center">还没有子公司接入——生成邀请码发给子公司管理员</div>}
      </div>
      <div className="flex flex-wrap gap-2 text-sm">
        {([
          ["/group/approvals", "P56 审批待办", isGroupManager(me.data!)],
          ["/group/reports", "P57 集团视图报表", isGroupManager(me.data!)],
          ["/group/browse", "P58 子公司只读浏览", isGroupManager(me.data!)],
          ["/group/targets", "P59 集团目标", isGroupManager(me.data!)],
          ["/group/collisions", "P60 撞单仲裁", isGroupManager(me.data!)],
          ["/group/members", "P61 成员与管辖", isGroupAdmin(me.data!)],
          ["/approval-flows", "P62 审批组策略", true],
          ["/group/audit", "P63 跨租户审计", true],
          ["/group/ai-governance", "P64 集团 AI 治理", isGroupManager(me.data!)],
        ] as const).filter(([, , ok]) => !!ok).map(([to, label]) => (
          <Link key={to} to={to} className="border rounded px-3 py-1.5 text-sm hover:bg-secondary">{label}</Link>
        ))}
      </div>
    </div>
  );
}
