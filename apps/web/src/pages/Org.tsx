/** P48 组织与角色：部门树 + 成员 + 5 内置角色与复制裁剪。 */
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";

interface Dept { id: number; parent_id: number | null; name: string; path: string; leader_user_id: number | null }
interface Role { id: number; code: string; name: string; builtin: number; data_scope: number; permissions: Record<string, unknown> }
interface Member { membership_id: number; user_id: number; email: string; realname: string | null; status: number; dept_id: number | null; roles: { code: string; name: string; data_scope: number }[] }

const SCOPES = ["本人", "本部门及以下", "全租户"];

export default function Org() {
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
  const [newMember, setNewMember] = useState({ email: "", realname: "", password: "", role_codes: "sales_rep" });
  const createMember = useMutation({
    mutationFn: () => api.post("/org/members", { ...newMember, role_codes: newMember.role_codes.split(",").map((s) => s.trim()).filter(Boolean) }),
    onSuccess: () => { setShowNewMember(false); qc.invalidateQueries({ queryKey: ["members"] }); },
  });

  return (
    <div className="grid grid-cols-3 gap-4">
      <div className="bg-white rounded-lg shadow p-4">
        <div className="text-sm font-medium mb-2">组织树</div>
        {(depts.data?.data ?? []).map((d) => (
          <div key={d.id} className="text-sm py-1" style={{ paddingLeft: (d.path.split("/").length - 2) * 16 }}>
            🏢 {d.name} <span className="text-xs text-gray-400">{d.path}</span>
          </div>
        ))}
        <div className="flex gap-2 mt-3">
          <input className="flex-1 border rounded px-2 py-1 text-sm" placeholder="新部门名称" value={deptName} onChange={(e) => setDeptName(e.target.value)} />
          <button disabled={!deptName || createDept.isPending} onClick={() => createDept.mutate()} className="bg-blue-600 text-white rounded px-3 text-sm disabled:opacity-50">添加</button>
        </div>
      </div>

      <div className="bg-white rounded-lg shadow p-4">
        <div className="flex items-center justify-between mb-2">
          <div className="text-sm font-medium">角色（内置 5 + 自定义裁剪）</div>
          <button onClick={() => setShowNewRole(true)} className="text-xs border rounded px-2 py-1 hover:bg-gray-50">复制角色</button>
        </div>
        {(roles.data?.data ?? []).map((r) => (
          <div key={r.id} className="py-1.5 border-b last:border-0 text-sm flex justify-between items-center">
            <span>
              {r.builtin ? <span className="text-gray-400 mr-1 text-xs">内置</span> : <span className="text-blue-500 mr-1 text-xs">自定义</span>}
              {r.name}
            </span>
            <span className="text-xs text-gray-400">数据范围：{SCOPES[r.data_scope - 1]}</span>
          </div>
        ))}
      </div>

      <div className="bg-white rounded-lg shadow p-4">
        <div className="flex items-center justify-between mb-2">
          <div className="text-sm font-medium">成员</div>
          <button onClick={() => setShowNewMember(true)} className="text-xs border rounded px-2 py-1 hover:bg-gray-50">+ 添加成员</button>
        </div>
        {(members.data?.data ?? []).map((m) => (
          <div key={m.membership_id} className="py-1.5 border-b last:border-0 text-sm">
            <div className="flex justify-between">
              <span>{m.realname} <span className="text-gray-400 text-xs">{m.email}</span></span>
              <span className="text-xs text-gray-400">{m.status === 1 ? "正式" : "待激活"}</span>
            </div>
            <div className="text-xs text-gray-500">{m.roles.map((r) => r.name).join(" / ")}</div>
          </div>
        ))}
      </div>

      {showNewRole && (
        <Modal onClose={() => setShowNewRole(false)} title="复制内置角色并裁剪">
          <select className="w-full border rounded px-3 py-2 text-sm" value={newRole.base_code} onChange={(e) => setNewRole({ ...newRole, base_code: e.target.value })}>
            {(roles.data?.data ?? []).filter((r) => r.builtin).map((r) => <option key={r.code} value={r.code}>{r.name}</option>)}
          </select>
          <input className="w-full border rounded px-3 py-2 text-sm" placeholder="新角色标识（英文）" value={newRole.code} onChange={(e) => setNewRole({ ...newRole, code: e.target.value })} />
          <input className="w-full border rounded px-3 py-2 text-sm" placeholder="新角色名称" value={newRole.name} onChange={(e) => setNewRole({ ...newRole, name: e.target.value })} />
          <select className="w-full border rounded px-3 py-2 text-sm" value={newRole.data_scope} onChange={(e) => setNewRole({ ...newRole, data_scope: Number(e.target.value) })}>
            {SCOPES.map((s, i) => <option key={s} value={i + 1}>数据范围：{s}</option>)}
          </select>
          <button disabled={!newRole.code || !newRole.name} onClick={() => createRole.mutate()} className="w-full bg-blue-600 text-white rounded py-2 text-sm disabled:opacity-50">创建</button>
        </Modal>
      )}
      {showNewMember && (
        <Modal onClose={() => setShowNewMember(false)} title="添加成员">
          <input className="w-full border rounded px-3 py-2 text-sm" placeholder="邮箱" value={newMember.email} onChange={(e) => setNewMember({ ...newMember, email: e.target.value })} />
          <input className="w-full border rounded px-3 py-2 text-sm" placeholder="姓名" value={newMember.realname} onChange={(e) => setNewMember({ ...newMember, realname: e.target.value })} />
          <input className="w-full border rounded px-3 py-2 text-sm" placeholder="初始密码（≥8 位字母+数字）" value={newMember.password} onChange={(e) => setNewMember({ ...newMember, password: e.target.value })} />
          <input className="w-full border rounded px-3 py-2 text-sm" placeholder="角色（逗号分隔，如 sales_rep,bid_staff）" value={newMember.role_codes} onChange={(e) => setNewMember({ ...newMember, role_codes: e.target.value })} />
          <button disabled={!newMember.email || !newMember.password || createMember.isPending} onClick={() => createMember.mutate()} className="w-full bg-blue-600 text-white rounded py-2 text-sm disabled:opacity-50">创建</button>
        </Modal>
      )}
    </div>
  );
}

function Modal({ title, children, onClose }: { title: string; children: React.ReactNode; onClose: () => void }) {
  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-white rounded-lg p-6 w-96 space-y-3" onClick={(e) => e.stopPropagation()}>
        <h3 className="font-medium">{title}</h3>
        {children}
      </div>
    </div>
  );
}
