/** P20 日历(I2→I5):按月聚合「拜访计划(plan_time)+ 任务截止(deadline)」。
 *  服务端无独立 calendar 端点——与移动端同源聚合口径(/visits + /tasks,数据权限随 scope)。 */
import { Button, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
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
        <Button className={BTN_PLAIN} onClick={() => shift(-1)}>‹ 上月</Button>
        <span className="font-semibold">{month}</span>
        <Button className={BTN_PLAIN} onClick={() => shift(1)}>下月 ›</Button>
        <Button className={`${BTN_PLAIN} ml-auto`} onClick={() => setMonth(monthOf(new Date()))}>回到本月</Button>
      </div>
      <div className={`${CARD} overflow-hidden`}>
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow><TableHead className={TH}>日期</TableHead><TableHead className={TH}>类型</TableHead><TableHead className={TH}>内容</TableHead><TableHead className={TH}>状态</TableHead><TableHead className={TH}>相关人</TableHead></TableRow>
          </TableHeader>
          <TableBody>
            {days.map((day) => (
              <>
                {byDay[day].visits.map((v) => (
                  <TableRow key={`v${v.id}`} className="border-t">
                    <TableCell className={TD}>{day}</TableCell>
                    <TableCell className={TD}>📍 拜访{v.visit_type ? ` · ${v.visit_type}` : ""}</TableCell>
                    <TableCell className={TD}>{v.purpose ?? "-"}</TableCell>
                    <TableCell className={TD}>{v.status === 1 ? "已完成" : "计划"}</TableCell>
                    <TableCell className={TD}>{v.creator_name ?? "-"}</TableCell>
                  </TableRow>
                ))}
                {byDay[day].tasks.map((t) => (
                  <TableRow key={`t${t.id}`} className="border-t">
                    <TableCell className={TD}>{day}</TableCell>
                    <TableCell className={TD}>✅ 任务</TableCell>
                    <TableCell className={TD}>{t.title}</TableCell>
                    <TableCell className={`${TD} ${t.status === 2 ? "text-gray-400" : "text-amber-600"}`}>{t.status === 2 ? "已完成" : "截止"}</TableCell>
                    <TableCell className={TD}>-</TableCell>
                  </TableRow>
                ))}
              </>
            ))}
          </TableBody>
        </Table>
        {!days.length && <div className="p-8 text-sm text-gray-400 text-center">{month} 本月无拜访计划与任务截止</div>}
      </div>
    </div>
  );
}
