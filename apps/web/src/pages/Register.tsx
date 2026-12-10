/** P47 注册引导（W1 静态向导：创建租户 + 管理员）。步骤 0 表单校验走 RHF + Zod（W1.3，schema 来自 @nova/shared）。 */
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { useAuthStore } from "@/stores/auth";
import { registerSchema, type RegisterInput } from "@/lib/schemas";
import { Button, Input } from "@/components/ui";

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
    <div className="min-h-screen flex items-center justify-center bg-secondary">
      <div className="w-[480px] bg-background rounded-lg shadow p-8">
        <h1 className="text-xl font-semibold mb-2">{t("register.title")}</h1>
        <div className="flex gap-2 mb-6">
          {STEPS.map((s, i) => (
            <div key={i} className={`flex-1 text-xs text-center py-1 rounded ${i <= step ? "bg-primary text-primary-foreground" : "bg-secondary text-muted-foreground"}`}>{s}</div>
          ))}
        </div>
        {step === 0 && (
          <div className="space-y-3">
            {error && <div role="alert" className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{error}</div>}
            <Input placeholder={t("register.tenantName")} aria-label={t("register.tenantName")} {...register("tenant_name")} />
            {errors.tenant_name && <div className="text-xs text-destructive">{errors.tenant_name.message}</div>}
            <Input placeholder={t("register.adminEmail")} aria-label={t("register.adminEmail")} autoComplete="email" {...register("admin_email")} />
            {errors.admin_email && <div className="text-xs text-destructive">{errors.admin_email.message}</div>}
            <Input placeholder={t("register.adminName")} aria-label={t("register.adminName")} {...register("admin_name")} />
            {errors.admin_name && <div className="text-xs text-destructive">{errors.admin_name.message}</div>}
            <Input placeholder={t("register.adminPassword")} aria-label={t("register.adminPassword")} type="password" autoComplete="new-password" {...register("admin_password")} />
            {errors.admin_password && <div className="text-xs text-destructive">{errors.admin_password.message}</div>}
            <Button type="button" disabled={loading} onClick={submit} className="w-full">
              {loading ? t("register.creating") : t("register.submit")}
            </Button>
            <div className="text-xs text-muted-foreground text-center">
              {t("register.hasAccount")}<Link to="/login" className="text-primary underline">{t("register.toLogin")}</Link>
            </div>
          </div>
        )}
        {step === 1 && (
          <div className="space-y-4 text-sm">
            <p>{t("register.created")}</p>
            <ul className="list-disc pl-5 text-muted-foreground space-y-1">
              <li>{t("register.guide1")}</li>
              <li>{t("register.guide2")}</li>
              <li>{t("register.guide3")}</li>
            </ul>
            <Button onClick={() => navigate("/")} className="w-full bg-primary text-white rounded py-2 text-sm">{t("register.enter")}</Button>
          </div>
        )}
      </div>
    </div>
  );
}
