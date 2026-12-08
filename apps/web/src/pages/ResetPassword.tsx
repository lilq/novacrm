/** 密码重置落地页：token 来自重置邮件/短信链接（一次性、30 分钟有效）。 */
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "@/api/client";

export default function ResetPassword() {
  const [params] = useSearchParams();
  const token = useMemo(() => params.get("token") ?? "", [params]);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setMsg(null);
    if (password !== confirm) {
      setError("两次输入的新密码不一致");
      return;
    }
    setLoading(true);
    try {
      await api.post("/auth/password/reset", { token, new_password: password });
      setMsg("密码已重置，请使用新密码登录（旧会话已全部下线）");
      setPassword("");
      setConfirm("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "重置失败或链接已过期");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-gray-100">
      <form onSubmit={submit} className="w-96 bg-white rounded-lg shadow p-8 space-y-4">
        <h1 className="text-xl font-semibold text-center">重置密码</h1>
        {!token && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">链接缺少重置令牌，请重新申请</div>}
        {msg && <div className="text-sm text-green-700 bg-green-50 rounded px-3 py-2">{msg}</div>}
        {error && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{error}</div>}
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder="新密码（≥8 位含字母数字）" type="password"
               value={password} onChange={(e) => setPassword(e.target.value)} required />
        <input className="w-full border rounded px-3 py-2 text-sm" placeholder="确认新密码" type="password"
               value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
        <button disabled={loading || !token || password.length < 8}
                className="w-full bg-blue-600 text-white rounded py-2 text-sm disabled:opacity-50">
          {loading ? "提交中…" : "重置密码"}
        </button>
        <div className="text-xs text-gray-500 text-center">
          <Link to="/login" className="text-blue-600 underline">返回登录</Link>
        </div>
      </form>
    </div>
  );
}
