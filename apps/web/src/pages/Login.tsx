/** 登录页。 */
import { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { api } from "@/api/client";
import { useAuthStore } from "@/stores/auth";

export default function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const setSession = useAuthStore((s) => s.setSession);
  const navigate = useNavigate();

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const { data } = await api.post<never>("/auth/login", { email, password });
      setSession(data as never);
      navigate("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "登录失败");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-gray-100">
      <form onSubmit={submit} className="w-96 bg-white rounded-lg shadow p-8 space-y-4">
        <h1 className="text-xl font-semibold text-center">NovaCRM 登录</h1>
        {error && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{error}</div>}
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder="邮箱" value={email} onChange={(e) => setEmail(e.target.value)} required />
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder="密码" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        <button disabled={loading} className="w-full bg-blue-600 text-white rounded py-2 text-sm disabled:opacity-50">
          {loading ? "登录中…" : "登录"}
        </button>
        <div className="text-xs text-gray-500 text-center">
          没有工作区？<Link to="/register" className="text-blue-600 underline">注册新租户</Link>
        </div>
      </form>
    </div>
  );
}
