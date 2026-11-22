/** P01 工作台：待办 + 统计 + 简报 + 快捷入口（I1 AI 录入；I2 每日简报）。 */
import { useState } from "react";
import { useQuery, useQueryClient, useMutation } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "@/api/client";
import { fmtDate } from "@/i18n";
import AiCaptureDialog from "./AiCapture";
import CopilotDialog from "./Copilot";

interface Task { id: number; title: string; deadline: string | null; status: number; overdue: boolean }
interface Lead { id: number; project_name: string; status: number; stale: boolean }
interface BriefItem { type: string; obj_type: string; obj_id: number; title: string; reason: string; suggestion: string }

const LEAD_STATUS_KEYS = ["pending", "following", "nurture", "established", "invalid"];

const BRIEF_ICON: Record<string, string> = {
  overdue_task: "⚠️",
  lead_due: "📞",
  commitment_due: "🤝",
  customer_stale: "🏢",
  pool_hint: "🌊",
};

export default function Dashboard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const todos = useQuery({ queryKey: ["inbox-todos"], queryFn: () => api.get<Task[]>("/inbox/todos") });
  const leads = useQuery({ queryKey: ["leads", "recent"], queryFn: () => api.get<Lead[]>("/leads?page_size=5") });
  const tasks = useQuery({ queryKey: ["tasks", "recent"], queryFn: () => api.get<Task[]>("/tasks?page_size=5") });
  const brief = useQuery({
    queryKey: ["brief"],
    queryFn: () => api.get<BriefItem[]>("/brief"),
    retry: false, // 403 BRIEF.DISABLED 时静默不显示
    refetchInterval: 120_000,
  });
  const [showCapture, setShowCapture] = useState(false);
  const [showCopilot, setShowCopilot] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const recordFollow = useMutation({
    mutationFn: (item: BriefItem) => {
      const content = window.prompt(t("dashboard.briefRecordPrompt", { title: item.title }));
      if (!content) throw new Error("cancelled");
      const typeMap: Record<string, number> = { lead: 1, customer: 2, opportunity: 3 };
      return api.post("/activities", {
        activity_type: typeMap[item.obj_type] ?? 1,
        activity_type_id: item.obj_id,
        content,
      });
    },
    onSuccess: () => {
      setMsg(null);
      void qc.invalidateQueries({ queryKey: ["brief"] });
    },
    onError: (e: unknown) => {
      if (!(e instanceof Error && e.message === "cancelled")) setMsg("记录失败，请重试");
    },
  });

  const briefItems = brief.data?.data ?? [];
  const briefDisabled = brief.error instanceof ApiError && (brief.error as ApiError).code === "BRIEF.DISABLED";
  const overdue = (todos.data?.data ?? []).filter((td) => td.overdue).length;

  return (
    <div className="space-y-6">
      <div className="flex justify-end gap-2">
        <button onClick={() => setShowCopilot(true)} className="border rounded px-4 py-2 text-sm hover:bg-gray-50">
          {"🧩 AI 助手（建任务/跟进/补要素 → 提案确认）"}
        </button>
        <button onClick={() => setShowCapture(true)} className="bg-blue-600 text-white rounded px-4 py-2 text-sm">
          {"🤖 AI 录入（粘贴记录 → 自动建线索）"}
        </button>
      </div>
      {showCopilot && (
        <CopilotDialog onClose={() => setShowCopilot(false)} />
      )}
      {showCapture && (
        <AiCaptureDialog
          onClose={() => {
            setShowCapture(false);
            void qc.invalidateQueries({ queryKey: ["leads", "recent"] });
            void qc.invalidateQueries({ queryKey: ["inbox-todos"] });
          }}
        />
      )}

      {!briefDisabled && (
        <div className="bg-white rounded-lg shadow p-4">
          <div className="flex items-center justify-between mb-2">
            <div className="text-sm font-medium">{t("dashboard.briefTitle")}</div>
            <div className="text-xs text-gray-400">{t("dashboard.briefNote")}</div>
          </div>
          {msg && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2 mb-2">{msg}</div>}
          <div className="space-y-2">
            {briefItems.map((b, i) => (
              <div key={`${b.type}-${b.obj_id}-${i}`} className="flex items-start gap-2 text-sm border rounded px-3 py-2">
                <span className="text-base leading-5">{BRIEF_ICON[b.type] ?? "📌"}</span>
                <div className="flex-1 min-w-0">
                  <div className="font-medium truncate">
                    {b.obj_type === "lead" ? (
                      <Link to={`/leads/${b.obj_id}`} className="hover:text-blue-600">{b.title}</Link>
                    ) : b.obj_type === "customer" ? (
                      <Link to={`/customers/${b.obj_id}`} className="hover:text-blue-600">{b.title}</Link>
                    ) : (
                      b.title
                    )}
                  </div>
                  <div className="text-xs text-gray-500 mt-0.5">{b.reason}</div>
                  <div className="text-xs text-gray-400 mt-0.5">建议：{b.suggestion}</div>
                </div>
                {(b.obj_type === "lead" || b.obj_type === "customer" || b.obj_type === "opportunity") && (
                  <button
                    onClick={() => recordFollow.mutate(b)}
                    disabled={recordFollow.isPending}
                    className="shrink-0 text-xs border rounded px-2.5 py-1 hover:bg-gray-50"
                  >
                    {t("dashboard.briefRecord")}
                  </button>
                )}
              </div>
            ))}
            {!briefItems.length && !brief.isLoading && <div className="text-sm text-gray-400 py-3 text-center">{t("dashboard.briefEmpty")}</div>}
            {brief.isLoading && <div className="text-sm text-gray-400 py-3 text-center">{t("common.loading")}</div>}
          </div>
        </div>
      )}

      <div className="grid grid-cols-4 gap-4">
        <StatCard label={t("dashboard.pendingTasks")} value={tasks.data?.total ?? 0} />
        <StatCard label={t("dashboard.overdueTasks")} value={overdue} warn={overdue > 0} />
        <StatCard label={t("dashboard.totalLeads")} value={leads.data?.total ?? 0} />
        <StatCard label={t("dashboard.pendingLeads")} value={(leads.data?.data ?? []).filter((l) => l.status === 0).length} />
      </div>
      <div className="grid grid-cols-2 gap-4">
        <Card title={t("dashboard.myTodos")}>
          {(todos.data?.data ?? []).slice(0, 8).map((td) => (
            <div key={td.id} className="flex justify-between py-1.5 border-b last:border-0 text-sm">
              <span>{td.title}</span>
              <span className={td.overdue ? "text-red-600" : "text-gray-400"}>{fmtDate(td.deadline) ?? t("common.noDeadline")}</span>
            </div>
          ))}
          {!todos.data?.data?.length && <Empty text={t("dashboard.noTodos")} />}
        </Card>
        <Card title={t("dashboard.recentLeads")}>
          {(leads.data?.data ?? []).map((l) => (
            <Link key={l.id} to={`/leads/${l.id}`} className="flex justify-between py-1.5 border-b last:border-0 text-sm hover:text-blue-600">
              <span>{l.stale && <span className="text-red-500 mr-1" title={t("leads.staleMark")}>●</span>}{l.project_name}</span>
              <span className="text-gray-400">{t(`leads.status.${LEAD_STATUS_KEYS[l.status]}`)}</span>
            </Link>
          ))}
          {!leads.data?.data?.length && <Empty text={t("dashboard.noLeads")} />}
        </Card>
      </div>
    </div>
  );
}

function StatCard({ label, value, warn }: { label: string; value: number; warn?: boolean }) {
  return (
    <div className={`bg-white rounded-lg shadow p-4 ${warn ? "border-l-4 border-red-500" : ""}`}>
      <div className="text-xs text-gray-500">{label}</div>
      <div className={`text-2xl font-semibold ${warn ? "text-red-600" : ""}`}>{value}</div>
    </div>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="bg-white rounded-lg shadow p-4">
      <div className="text-sm font-medium mb-2">{title}</div>
      {children}
    </div>
  );
}

function Empty({ text }: { text: string }) {
  return <div className="text-sm text-gray-400 py-4 text-center">{text}</div>;
}
