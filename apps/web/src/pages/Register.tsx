/** P47 注册引导（W1 静态向导：创建租户 + 管理员）。步骤 0 表单校验走 RHF + Zod（W1.3，schema 来自 @nova/shared）。 */
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { useAuthStore } from "@/stores/auth";
import { registerSchema, type RegisterInput } from "@/lib/schemas";

export default function Register() {
  const { t } = useTranslation();
  const [step, setStep] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const setSession = useAuthStore((s) => s.setSession);
  const navigate = useNavigate();
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<RegisterInput>({ resolver: zodResolver(registerSchema) });

  const STEPS = [t("register.steps.0"), t("register.steps.1"), t("register.steps.2")];

  const submit = handleSubmit(async (values) => {
    setError(null);
    setLoading(true);
    try {
      await api.post("/auth/register", values);
      const { data } = await api.post<never>("/auth/login", { email: values.admin_email, password: values.admin_password });
      setSession(data as never);
      setStep(1);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("login.failed"));
    } finally {
      setLoading(false);
    }
  });

  return (
    <div className="min-h-screen flex items-center justify-center bg-gray-100">
      <div className="w-[480px] bg-white rounded-lg shadow p-8">
        <h1 className="text-xl font-semibold mb-2">{t("register.title")}</h1>
        <div className="flex gap-2 mb-6">
          {STEPS.map((s, i) => (
            <div key={i} className={`flex-1 text-xs text-center py-1 rounded ${i <= step ? "bg-blue-600 text-white" : "bg-gray-100 text-gray-500"}`}>{s}</div>
          ))}
        </div>
        {step === 0 && (
          <div className="space-y-3">
            {error && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{error}</div>}
            <input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("register.tenantName")} {...register("tenant_name")} />
            {errors.tenant_name && <div className="text-xs text-red-600">{errors.tenant_name.message}</div>}
            <input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("register.adminEmail")} {...register("admin_email")} />
            {errors.admin_email && <div className="text-xs text-red-600">{errors.admin_email.message}</div>}
            <input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("register.adminName")} {...register("admin_name")} />
            {errors.admin_name && <div className="text-xs text-red-600">{errors.admin_name.message}</div>}
            <input className="w-full border rounded px-3 py-2 text-sm" placeholder={t("register.adminPassword")} type="password" {...register("admin_password")} />
            {errors.admin_password && <div className="text-xs text-red-600">{errors.admin_password.message}</div>}
            <button disabled={loading} onClick={submit} className="w-full bg-blue-600 text-white rounded py-2 text-sm disabled:opacity-50">
              {loading ? t("register.creating") : t("register.submit")}
            </button>
            <div className="text-xs text-gray-500 text-center">
              {t("register.hasAccount")}<Link to="/login" className="text-blue-600 underline">{t("register.toLogin")}</Link>
            </div>
          </div>
        )}
        {step === 1 && (
          <div className="space-y-4 text-sm">
            <p>{t("register.created")}</p>
            <ul className="list-disc pl-5 text-gray-600 space-y-1">
              <li>{t("register.guide1")}</li>
              <li>{t("register.guide2")}</li>
              <li>{t("register.guide3")}</li>
            </ul>
            <button onClick={() => navigate("/")} className="w-full bg-blue-600 text-white rounded py-2 text-sm">{t("register.enter")}</button>
          </div>
        )}
      </div>
    </div>
  );
}
