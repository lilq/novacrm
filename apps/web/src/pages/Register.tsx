/** P47 注册引导（W1 静态向导：创建租户 + 管理员）。 */
import { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { api } from "@/api/client";
import { useAuthStore } from "@/stores/auth";

const STEPS = ["创建工作区", "邀请成员（可跳过）", "开始使用"];

export default function Register() {
  const [step, setStep] = useState(0);
  const [form, setForm] = useState({ tenant_name: "", admin_email: "", admin_password: "", admin_name: "管理员" });
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const setSession = useAuthStore((s) => s.setSession);
  const navigate = useNavigate();

  const submit = async () => {
    setError(null);
    setLoading(true);
    try {
      await api.post("/auth/register", form);
      const { data } = await api.post<never>("/auth/login", { email: form.admin_email, password: form.admin_password });
      setSession(data as never);
      setStep(1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "注册失败");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-gray-100">
      <div className="w-[480px] bg-white rounded-lg shadow p-8">
        <h1 className="text-xl font-semibold mb-2">注册 NovaCRM 工作区</h1>
        <div className="flex gap-2 mb-6">
          {STEPS.map((s, i) => (
            <div key={s} className={`flex-1 text-xs text-center py-1 rounded ${i <= step ? "bg-blue-600 text-white" : "bg-gray-100 text-gray-500"}`}>{s}</div>
          ))}
        </div>
        {step === 0 && (
          <div className="space-y-3">
            {error && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{error}</div>}
            <input className="w-full border rounded px-3 py-2 text-sm" placeholder="企业/工作区名称" value={form.tenant_name} onChange={(e) => setForm({ ...form, tenant_name: e.target.value })} />
            <input className="w-full border rounded px-3 py-2 text-sm" placeholder="管理员邮箱" value={form.admin_email} onChange={(e) => setForm({ ...form, admin_email: e.target.value })} />
            <input className="w-full border rounded px-3 py-2 text-sm" placeholder="管理员姓名" value={form.admin_name} onChange={(e) => setForm({ ...form, admin_name: e.target.value })} />
            <input className="w-full border rounded px-3 py-2 text-sm" placeholder="密码（≥8 位，含字母和数字）" type="password" value={form.admin_password} onChange={(e) => setForm({ ...form, admin_password: e.target.value })} />
            <button disabled={loading || !form.tenant_name || !form.admin_email || form.admin_password.length < 8} onClick={submit} className="w-full bg-blue-600 text-white rounded py-2 text-sm disabled:opacity-50">
              {loading ? "创建中…" : "创建工作区并登录"}
            </button>
            <div className="text-xs text-gray-500 text-center">
              已有工作区？<Link to="/login" className="text-blue-600 underline">去登录</Link>
            </div>
          </div>
        )}
        {step === 1 && (
          <div className="space-y-4 text-sm">
            <p>工作区已创建 ✅（W1 静态向导：后续步骤为占位引导）</p>
            <ul className="list-disc pl-5 text-gray-600 space-y-1">
              <li>在「组织与角色」中邀请成员、创建部门</li>
              <li>在「线索」中录入或导入第一条线索</li>
              <li>公海规则与 AI 能力将随后续版本开放</li>
            </ul>
            <button onClick={() => navigate("/")} className="w-full bg-blue-600 text-white rounded py-2 text-sm">进入工作台</button>
          </div>
        )}
      </div>
    </div>
  );
}
