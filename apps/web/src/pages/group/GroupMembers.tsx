/** P61 集团成员与管辖（I7）：集团账户管理员维护集团成员、集团角色与管辖范围。
 *
 * 管辖范围**默认空 = 无管辖**（〔R10〕）：集团管理/审批人员只能看到/处理其管辖范围内子公司的数据；
 * 集团账户管理员不因该身份获得数据权限（〔R8〕）。角色与管辖的变更即时生效。 */
import { Button, Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { GROUP_ROLE_LABELS } from "../../hooks/useMe";
import { Badge, BTN, BTN_PLAIN, CARD, INPUT, Notice, PageHead, TD, TH, WideModal, useMsg } from "../i7ui";
import { GroupGate } from "./GroupGate";

interface Member { membership_id: string; user_id: string; email: string; realname: string; group_roles: string[]; scope: string[]; scope_names: Record<string, string> }
interface Subsidiary { tenant_id: string; name: string }

/** 添加成员与角色编辑可选的集团角色：group_admin 的授予/移除由服务端另行限制（不能经添加成员接口直接给）。 */
const ASSIGNABLE = ["group_manager", "group_approver"];

export default function GroupMembers() {
  const qc = useQueryClient();
  const m = useMsg();
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ email: "", realname: "", password: "", roles: [] as string[] });
  const [scopeFor, setScopeFor] = useState<Member | null>(null);
  const [scope, setScope] = useState<string[]>([]);

  const members = useQuery({ queryKey: ["group-members"], queryFn: () => api.get<Member[]>("/group/members") });
  const subs = useQuery({ queryKey: ["group-subsidiaries"], queryFn: () => api.get<Subsidiary[]>("/group/subsidiaries") });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["group-members"] });

  const add = useMutation({
    mutationFn: () => api.post("/group/members", { email: form.email.trim(), realname: form.realname.trim(), password: form.password || null, role_codes: form.roles }),
    onSuccess: () => { m.ok("成员已加入集团账户"); setShowNew(false); setForm({ email: "", realname: "", password: "", roles: [] }); refresh(); },
    onError: (e) => m.err(e, "添加失败"),
  });
  const setRole = useMutation({
    mutationFn: (vars: { id: string; roles: string[] }) => api.put(`/group/members/${vars.id}/role`, { role_codes: vars.roles }),
    onSuccess: () => { m.ok("集团角色已更新（即时生效）"); refresh(); },
    onError: (e) => m.err(e, "角色更新失败"),
  });
  const saveScope = useMutation({
    mutationFn: () => api.put(`/group/members/${scopeFor!.membership_id}/scope`, { biz_tenant_ids: scope }),
    onSuccess: () => { m.ok(scope.length ? "管辖范围已更新（即时生效）" : "已收回该成员的全部管辖"); setScopeFor(null); refresh(); },
    onError: (e) => m.err(e, "管辖范围更新失败"),
  });

  const toggle = (arr: string[], v: string) => (arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);
  return (
    <GroupGate roles={["admin"]}>
      <div className="space-y-4">
        <PageHead page="P61" title="集团成员与管辖" desc="管辖范围默认为空（无管辖）：集团管理/审批人员只能触及被授予的子公司；集团账户管理员本身没有集团数据权限。"
          right={<Button className={BTN} onClick={() => setShowNew(true)}>添加集团成员</Button>} />
        <Notice msg={m.msg} />
        <div className={`${CARD} overflow-hidden`}>
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow><TableHead className={TH}>成员</TableHead><TableHead className={TH}>集团角色</TableHead><TableHead className={TH}>管辖的子公司</TableHead><TableHead className={TH}>操作</TableHead></TableRow>
            </TableHeader>
            <TableBody>
              {(members.data?.data ?? []).map((x) => (
                <TableRow key={x.membership_id} className="border-t align-top">
                  <TableCell className={`${TD} font-medium`}>{x.realname || x.email}<div className="text-xs text-gray-400">{x.email}</div></TableCell>
                  <TableCell className={TD}>
                    <div className="flex flex-wrap gap-3">
                      {x.group_roles.includes("group_admin") && <Badge tone="blue">{GROUP_ROLE_LABELS.group_admin}</Badge>}
                      {ASSIGNABLE.map((r) => (
                        <label key={r} className="text-xs">
                          <Input type="checkbox" className="mr-1" checked={x.group_roles.includes(r)} disabled={setRole.isPending}
                            onChange={(e) => setRole.mutate({ id: x.membership_id, roles: e.target.checked ? [...x.group_roles, r] : x.group_roles.filter((y) => y !== r) })} />
                          {GROUP_ROLE_LABELS[r]}
                        </label>
                      ))}
                    </div>
                  </TableCell>
                  <TableCell className={TD}>
                    {x.scope.length ? (
                      <div className="flex flex-wrap gap-1">{x.scope.map((t) => <Badge key={t} tone="gray">{x.scope_names[t] ?? t}</Badge>)}</div>
                    ) : <span className="text-xs text-gray-400">无管辖</span>}
                  </TableCell>
                  <TableCell className={TD}><Button className={BTN_PLAIN} onClick={() => { setScopeFor(x); setScope(x.scope); }}>设置管辖</Button></TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </div>

      {showNew && (
        <WideModal title="添加集团成员" onClose={() => setShowNew(false)}>
          <Notice msg={m.msg} />
          <div className="text-xs text-muted-foreground">新成员须设置含字母数字的初始密码；已是平台用户则无需密码。集团账户管理员的授予不在此处进行。</div>
          <Input className={`${INPUT} w-full`} placeholder="邮箱" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          <Input className={`${INPUT} w-full`} placeholder="姓名" value={form.realname} onChange={(e) => setForm({ ...form, realname: e.target.value })} />
          <Input className={`${INPUT} w-full`} type="password" placeholder="初始密码（新用户必填）" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          <div className="flex gap-4 text-sm">
            {ASSIGNABLE.map((r) => (
              <label key={r}><Input type="checkbox" className="mr-1" checked={form.roles.includes(r)} onChange={() => setForm({ ...form, roles: toggle(form.roles, r) })} />{GROUP_ROLE_LABELS[r]}</label>
            ))}
          </div>
          <div className="flex justify-end gap-2">
            <Button className={BTN_PLAIN} onClick={() => setShowNew(false)}>取消</Button>
            <Button className={BTN} disabled={!form.email.trim() || !form.realname.trim() || add.isPending} onClick={() => add.mutate()}>添加</Button>
          </div>
        </WideModal>
      )}

      {scopeFor && (
        <WideModal title={`设置管辖范围 · ${scopeFor.realname || scopeFor.email}`} onClose={() => setScopeFor(null)}>
          <Notice msg={m.msg} />
          <div className="text-xs text-muted-foreground">覆盖式设置：取消全部勾选即收回全部管辖。保存后即时生效。</div>
          {(subs.data?.data ?? []).map((s) => (
            <label key={s.tenant_id} className="text-sm"><Input type="checkbox" className="mr-2" checked={scope.includes(s.tenant_id)} onChange={() => setScope(toggle(scope, s.tenant_id))} />{s.name}</label>
          ))}
          {subs.isSuccess && !subs.data.data.length && <div className="text-xs text-gray-400">还没有子公司接入集团</div>}
          <div className="flex justify-end gap-2">
            <Button className={BTN_PLAIN} onClick={() => setScopeFor(null)}>取消</Button>
            <Button className={BTN} disabled={saveScope.isPending} onClick={() => saveScope.mutate()}>保存</Button>
          </div>
        </WideModal>
      )}
    </GroupGate>
  );
}
