/** P48 组织与角色：部门树 + 成员 + 5 内置角色与复制裁剪。 */
import { Button, Input, NativeSelect } from "@/components/ui";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";

import { useTranslation } from "react-i18next";

interface Dept { id: number; parent_id: number | null; name: string; path: string; leader_user_id: number | null }
interface Role { id: number; code: string; name: string; builtin: number; data_scope: number; permissions: Record<string, unknown> }
interface Member { membership_id: number; user_id: number; email: string; realname: string | null; status: number; dept_id: number | null; roles: { code: string; name: string; data_scope: number }[] }

const SCOPE_KEYS = ["org.scopes.0", "org.scopes.1", "org.scopes.2"];

export default function Org() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const depts = useQuery({ queryKey: ["depts"], queryFn: () => api.get<Dept[]>("/org/depts") });
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => api.get<Role[]>("/org/roles") });
  const members = useQuery({ queryKey: ["members"], queryFn: () => api.get<Member[]>("/org/members") });

  const [deptName, setDeptName] = useState("");
  const createDept = useMutation({
    mutationFn: () => api.post("/org/depts", { name: deptName }),
    onSuccess: () => { setDeptName(""); qc.invalidateQueries({ queryKey: ["depts"] }); },
  });
  const [showNewRole, setShowNewRole] = useState(false);
  const [newRole, setNewRole] = useState({ base_code: "sales_rep", code: "", name: "", data_scope: 1 });
  const createRole = useMutation({
    mutationFn: () => api.post("/org/roles", newRole),
    onSuccess: () => { setShowNewRole(false); qc.invalidateQueries({ queryKey: ["roles"] }); },
  });
  const [showNewMember, setShowNewMember] = useState(false);
  const [memberError, setMemberError] = useState<string | null>(null);
  const [newMember, setNewMember] = useState({ email: "", realname: "", password: "", role_codes: "sales_rep" });
  const createMember = useMutation({
    mutationFn: () => api.post("/org/members", { ...newMember, role_codes: newMember.role_codes.split(",").map((s) => s.trim()).filter(Boolean) }),
    onSuccess: () => { setMemberError(null); setShowNewMember(false); qc.invalidateQueries({ queryKey: ["members"] }); },
    onError: (e) => setMemberError(e instanceof Error ? e.message : "创建失败"),
  });

  return (
    <div className="grid grid-cols-3 gap-4">
      <div className="bg-background rounded-lg shadow p-4">
        <div className="text-sm font-medium mb-2">{t("org.deptTree")}</div>
        {(depts.data?.data ?? []).map((d) => (
          <div key={d.id} className="text-sm py-1" style={{ paddingLeft: (d.path.split("/").length - 2) * 16 }}>
            🏢 {d.name} <span className="text-xs text-gray-400">{d.path}</span>
          </div>
        ))}
        <div className="flex gap-2 mt-3">
          <Input className="flex-1 border rounded px-2 py-1 text-sm" placeholder={t("org.newDeptPlaceholder")} value={deptName} onChange={(e) => setDeptName(e.target.value)} />
          <Button disabled={!deptName || createDept.isPending} onClick={() => createDept.mutate()} className="bg-primary text-white rounded px-3 text-sm disabled:opacity-50">{t("org.addDept")}</Button>
        </div>
      </div>

      <div className="bg-background rounded-lg shadow p-4">
        <div className="flex items-center justify-between mb-2">
          <div className="text-sm font-medium">{t("org.roles")}</div>
          <Button onClick={() => setShowNewRole(true)} className="text-xs border rounded px-2 py-1 hover:bg-secondary">{t("org.copyRole")}</Button>
        </div>
        {(roles.data?.data ?? []).map((r) => (
          <div key={r.id} className="py-1.5 border-b last:border-0 text-sm flex justify-between items-center">
            <span>
              {r.builtin ? <span className="text-gray-400 mr-1 text-xs">{t("org.builtin")}</span> : <span className="text-blue-500 mr-1 text-xs">{t("org.custom")}</span>}
              {r.name}
            </span>
            <span className="text-xs text-gray-400">{t("org.dataScope")}：{t(SCOPE_KEYS[r.data_scope - 1])}</span>
          </div>
        ))}
      </div>

      <div className="bg-background rounded-lg shadow p-4">
        <div className="flex items-center justify-between mb-2">
          <div className="text-sm font-medium">{t("org.members")}</div>
          <Button onClick={() => setShowNewMember(true)} className="text-xs border rounded px-2 py-1 hover:bg-secondary">{t("org.addMember")}</Button>
        </div>
        {(members.data?.data ?? []).map((m) => (
          <div key={m.membership_id} className="py-1.5 border-b last:border-0 text-sm">
            <div className="flex justify-between">
              <span>{m.realname} <span className="text-gray-400 text-xs">{m.email}</span></span>
              <span className="text-xs text-gray-400">{m.status === 1 ? t("org.memberStatus.active") : t("org.memberStatus.pending")}</span>
            </div>
            <div className="text-xs text-muted-foreground">{m.roles.map((r) => r.name).join(" / ")}</div>
          </div>
        ))}
      </div>

      {showNewRole && (
        <Modal onClose={() => setShowNewRole(false)} title={t("org.roleModal.title")}>
          <NativeSelect className="w-full border rounded px-3 py-2 text-sm" value={newRole.base_code} onChange={(e) => setNewRole({ ...newRole, base_code: e.target.value })}>
            {(roles.data?.data ?? []).filter((r) => r.builtin).map((r) => <option key={r.code} value={r.code}>{r.name}</option>)}
          </NativeSelect>
          <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("org.roleModal.newCode")} value={newRole.code} onChange={(e) => setNewRole({ ...newRole, code: e.target.value })} />
          <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("org.roleModal.newName")} value={newRole.name} onChange={(e) => setNewRole({ ...newRole, name: e.target.value })} />
          <NativeSelect className="w-full border rounded px-3 py-2 text-sm" value={newRole.data_scope} onChange={(e) => setNewRole({ ...newRole, data_scope: Number(e.target.value) })}>
            {SCOPE_KEYS.map((k, i) => <option key={k} value={i + 1}>{t("org.dataScope")}：{t(k)}</option>)}
          </NativeSelect>
          <Button disabled={!newRole.code || !newRole.name} onClick={() => createRole.mutate()} className="w-full bg-primary text-white rounded py-2 text-sm disabled:opacity-50">{t("org.memberModal.submit")}</Button>
        </Modal>
      )}
      {showNewMember && (
        <Modal onClose={() => setShowNewMember(false)} title={t("org.memberModal.title")}>
          <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("org.memberModal.email")} value={newMember.email} onChange={(e) => setNewMember({ ...newMember, email: e.target.value })} />
          <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("org.memberModal.realname")} value={newMember.realname} onChange={(e) => setNewMember({ ...newMember, realname: e.target.value })} />
          <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("org.memberModal.password")} value={newMember.password} onChange={(e) => setNewMember({ ...newMember, password: e.target.value })} />
          <Input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("org.memberModal.roles")} value={newMember.role_codes} onChange={(e) => setNewMember({ ...newMember, role_codes: e.target.value })} />
          {memberError && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{memberError}</div>}
          {newMember.password.length > 0 && newMember.password.length < 8 && (
            <div className="text-xs text-amber-600">密码需 ≥8 位且同时包含字母和数字（安全规则）</div>
          )}
          <Button disabled={!newMember.email || !newMember.password || newMember.password.length < 8 || createMember.isPending} onClick={() => createMember.mutate()} className="w-full bg-primary text-white rounded py-2 text-sm disabled:opacity-50">{t("org.memberModal.submit")}</Button>
        </Modal>
      )}
    </div>
  );
}

function Modal({ title, children, onClose }: { title: string; children: React.ReactNode; onClose: () => void }) {
  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-background rounded-lg p-6 w-96 space-y-3" onClick={(e) => e.stopPropagation()}>
        <h3 className="font-medium">{title}</h3>
        {children}
      </div>
    </div>
  );
}
