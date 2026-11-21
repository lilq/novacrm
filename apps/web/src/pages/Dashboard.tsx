/** P01 工作台：待办 + 统计 + 快捷入口（I1 加快捷 AI 记录；I2 加简报）。 */
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtDate } from "@/i18n";
import AiCaptureDialog from "./AiCapture";

interface Task { id: number; title: string; deadline: string | null; status: number; overdue: boolean }
interface Lead { id: number; project_name: string; status: number; stale: boolean }

const LEAD_STATUS_KEYS = ["pending", "following", "nurture", "established", "invalid"];

export default function Dashboard() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const todos = useQuery({ queryKey: ["inbox-todos"], queryFn: () => api.get<Task[]>("/inbox/todos") });
  const leads = useQuery({ queryKey: ["leads", "recent"], queryFn: () => api.get<Lead[]>("/leads?page_size=5") });
  const tasks = useQuery({ queryKey: ["tasks", "recent"], queryFn: () => api.get<Task[]>("/tasks?page_size=5") });
  const [showCapture, setShowCapture] = useState(false);

  const overdue = (todos.data?.data ?? []).filter((td) => td.overdue).length;

  return (
    <div className="space-y-6">
      <div className="flex justify-end">
        <button onClick={() => setShowCapture(true)} className="bg-blue-600 text-white rounded px-4 py-2 text-sm">
          {"🤖 AI 录入（粘贴记录 → 自动建线索）"}
        </button>
      </div>
      {showCapture && (
        <AiCaptureDialog
          onClose={() => {
            setShowCapture(false);
            void qc.invalidateQueries({ queryKey: ["leads", "recent"] });
            void qc.invalidateQueries({ queryKey: ["inbox-todos"] });
          }}
        />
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
