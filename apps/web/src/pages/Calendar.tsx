/** P20 日历(I2→I5):按月聚合「拜访计划(plan_time)+ 任务截止(deadline)」。
 *  服务端无独立 calendar 端点——与移动端同源聚合口径(/visits + /tasks,数据权限随 scope)。 */
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { api } from "@/api/client";
import { BTN_PLAIN, CARD, PageHead, TD, TH } from "./i7ui";

interface VisitRow { id: number; visit_type: string | null; status: number; plan_time: string | null; purpose: string | null; creator_name: string | null }
interface TaskRow { id: number; title: string; deadline: string | null; status: number }

const monthOf = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
const dayOf = (s: string | null) => (s ? s.slice(0, 10) : "");

export default function Calendar() {
  const [month, setMonth] = useState(monthOf(new Date()));
  const visits = useQuery({ queryKey: ["cal-visits"], queryFn: () => api.get<VisitRow[]>("/visits?page_size=200"), retry: false });
  const tasks = useQuery({ queryKey: ["cal-tasks"], queryFn: () => api.get<TaskRow[]>("/tasks?page_size=200"), retry: false });

  const byDay = useMemo(() => {
    const map: Record<string, { visits: VisitRow[]; tasks: TaskRow[] }> = {};
    const bucket = (day: string) => (map[day] ??= { visits: [], tasks: [] });
    for (const v of visits.data?.data ?? []) {
      const day = dayOf(v.plan_time);
      if (day.startsWith(month)) bucket(day).visits.push(v);
    }
    for (const t of tasks.data?.data ?? []) {
      const day = dayOf(t.deadline);
      if (day.startsWith(month)) bucket(day).tasks.push(t);
    }
    return map;
  }, [visits.data, tasks.data, month]);
  const days = Object.keys(byDay).sort();
  const shift = (delta: number) => {
    const [y, m] = month.split("-").map(Number);
    setMonth(monthOf(new Date(y, m - 1 + delta, 1)));
  };

  return (
    <div className="space-y-4">
      <PageHead page="P20" title="日历" desc="拜访计划按计划时间、任务按截止时间按月聚合;数据范围随服务端 scope。新计划/任务分别在「拜访」与「任务」创建。" />
      <div className={`${CARD} p-3 flex gap-2 items-center text-sm`}>
        <button className={BTN_PLAIN} onClick={() => shift(-1)}>‹ 上月</button>
        <span className="font-semibold">{month}</span>
        <button className={BTN_PLAIN} onClick={() => shift(1)}>下月 ›</button>
        <button className={`${BTN_PLAIN} ml-auto`} onClick={() => setMonth(monthOf(new Date()))}>回到本月</button>
      </div>
      <div className={`${CARD} overflow-hidden`}>
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr><th className={TH}>日期</th><th className={TH}>类型</th><th className={TH}>内容</th><th className={TH}>状态</th><th className={TH}>相关人</th></tr>
          </thead>
          <tbody>
            {days.map((day) => (
              <>
                {byDay[day].visits.map((v) => (
                  <tr key={`v${v.id}`} className="border-t">
                    <td className={TD}>{day}</td>
                    <td className={TD}>📍 拜访{v.visit_type ? ` · ${v.visit_type}` : ""}</td>
                    <td className={TD}>{v.purpose ?? "-"}</td>
                    <td className={TD}>{v.status === 1 ? "已完成" : "计划"}</td>
                    <td className={TD}>{v.creator_name ?? "-"}</td>
                  </tr>
                ))}
                {byDay[day].tasks.map((t) => (
                  <tr key={`t${t.id}`} className="border-t">
                    <td className={TD}>{day}</td>
                    <td className={TD}>✅ 任务</td>
                    <td className={TD}>{t.title}</td>
                    <td className={`${TD} ${t.status === 2 ? "text-gray-400" : "text-amber-600"}`}>{t.status === 2 ? "已完成" : "截止"}</td>
                    <td className={TD}>-</td>
                  </tr>
                ))}
              </>
            ))}
          </tbody>
        </table>
        {!days.length && <div className="p-8 text-sm text-gray-400 text-center">{month} 本月无拜访计划与任务截止</div>}
      </div>
    </div>
  );
}
