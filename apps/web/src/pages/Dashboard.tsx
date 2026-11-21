/** P01 工作台：待办 + 统计 + 快捷入口（I2 加简报、I1 加快捷 AI 记录）。 */
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";

interface Task { id: number; title: string; deadline: string | null; status: number; overdue: boolean }
interface Lead { id: number; project_name: string; status: number; stale: boolean }

export default function Dashboard() {
  const todos = useQuery({ queryKey: ["inbox-todos"], queryFn: () => api.get<Task[]>("/inbox/todos") });
  const leads = useQuery({ queryKey: ["leads", "recent"], queryFn: () => api.get<Lead[]>("/leads?page_size=5") });
  const tasks = useQuery({ queryKey: ["tasks", "recent"], queryFn: () => api.get<Task[]>("/tasks?page_size=5") });

  const overdue = (todos.data?.data ?? []).filter((t) => t.overdue).length;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-4 gap-4">
        <StatCard label="待处理任务" value={tasks.data?.total ?? 0} />
        <StatCard label="逾期任务" value={overdue} warn={overdue > 0} />
        <StatCard label="线索总数" value={leads.data?.total ?? 0} />
        <StatCard label="待跟进线索" value={(leads.data?.data ?? []).filter((l) => l.status === 0).length} />
      </div>
      <div className="grid grid-cols-2 gap-4">
        <Card title="我的待办（P66 Inbox）">
          {(todos.data?.data ?? []).slice(0, 8).map((t) => (
            <div key={t.id} className="flex justify-between py-1.5 border-b last:border-0 text-sm">
              <span>{t.title}</span>
              <span className={t.overdue ? "text-red-600" : "text-gray-400"}>{t.deadline?.slice(0, 10) ?? "无期限"}</span>
            </div>
          ))}
          {!todos.data?.data?.length && <Empty text="暂无待办" />}
        </Card>
        <Card title="最近线索">
          {(leads.data?.data ?? []).map((l) => (
            <Link key={l.id} to={`/leads/${l.id}`} className="flex justify-between py-1.5 border-b last:border-0 text-sm hover:text-blue-600">
              <span>{l.stale && <span className="text-red-500 mr-1">●</span>}{l.project_name}</span>
              <span className="text-gray-400">{["待处理", "跟进中", "培育中", "已立项", "无效"][l.status]}</span>
            </Link>
          ))}
          {!leads.data?.data?.length && <Empty text="暂无线索" />}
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
