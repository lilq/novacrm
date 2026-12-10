/** 登录页：支持 MFA 二次输入与「忘记密码」申请。表单校验走 RHF + Zod（W1.3，schema 来自 @nova/shared）。 */
import { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { api, ApiError } from "@/api/client";
import { useAuthStore } from "@/stores/auth";
import { loginSchema, type LoginInput } from "@/lib/schemas";
import { Button, Input } from "@/components/ui";

export default function Login() {
  const { t } = useTranslation();
  const [mfaCode, setMfaCode] = useState("");
  const [mfaNeeded, setMfaNeeded] = useState(false);
  const [forgotMsg, setForgotMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const setSession = useAuthStore((s) => s.setSession);
  const navigate = useNavigate();
  const {
    register,
    handleSubmit,
    getValues,
    formState: { errors },
  } = useForm<LoginInput>({ resolver: zodResolver(loginSchema) });

  const submit = handleSubmit(async (values) => {
    setError(null);
    setForgotMsg(null); // 浏览器实测：旧提示会与新的字段错误并存，先清
    setLoading(true);
    try {
      const { data } = await api.post<never>("/auth/login", {
        email: values.email, password: values.password, mfa_code: mfaCode || undefined,
      });
      setSession(data as never);
      navigate("/");
    } catch (err) {
      if (err instanceof ApiError && err.code === "AUTH.MFA_REQUIRED") {
        setMfaNeeded(true);
        setError("该账号已启用两步验证，请输入认证器验证码或恢复码");
      } else {
        setError(err instanceof Error ? err.message : t("login.failed"));
      }
    } finally {
      setLoading(false);
    }
  });

  const forgot = async () => {
    setError(null);
    setForgotMsg(null);
    const email = getValues("email");
    if (!email) {
      setError("请先填写邮箱");
      return;
    }
    try {
      await api.post("/auth/password/forgot", { email });
    } catch {
      /* 服务端无论邮箱是否存在都返回同一文案；网络错误也不额外暴露信息 */
    }
    // 无论邮箱是否存在都显示同一提示（防枚举）
    setForgotMsg("如果该邮箱可用，重置指引已发送，请查收");
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-secondary">
      <form onSubmit={submit} className="w-96 bg-background rounded-lg shadow p-8 space-y-4">
        <h1 className="text-xl font-semibold text-center">{t("login.title")}</h1>
        {error && <div role="alert" className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{error}</div>}
        {forgotMsg && <div className="text-sm text-green-700 bg-green-50 rounded px-3 py-2">{forgotMsg}</div>}
        <Input placeholder={t("login.email")} aria-label={t("login.email")} autoComplete="username" {...register("email")} />
        {errors.email && <div className="text-xs text-destructive">{errors.email.message}</div>}
        <Input placeholder={t("login.password")} aria-label={t("login.password")} type="password" autoComplete="current-password" {...register("password")} />
        {errors.password && <div className="text-xs text-destructive">{errors.password.message}</div>}
        {mfaNeeded && (
          <Input placeholder="MFA 验证码 / 恢复码" aria-label="MFA 验证码" value={mfaCode} onChange={(e) => setMfaCode(e.target.value)} autoFocus />
        )}
        <Button type="submit" disabled={loading} className="w-full">
          {loading ? t("login.submitting") : t("login.submit")}
        </Button>
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <Button variant="link" type="button" className="underline" onClick={forgot}>忘记密码</Button>
          <span>{t("login.noAccount")}<Link to="/register" className="text-primary underline ml-1">{t("login.register")}</Link></span>
        </div>
      </form>
    </div>
  );
}
