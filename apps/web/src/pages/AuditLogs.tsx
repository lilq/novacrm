/** P54 日志与回收站：审计日志（append-only）；回收站 I5 落逻辑删两态展示。 */
import { Button, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";

interface AuditLog {
  id: number; category: string; actor_type: number; actor_name: string | null; action: string;
  target_type: string | null; target_id: string | null; before: unknown; after: unknown; time: string;
}

interface RecycleItem { obj_type: string; obj_type_id: number; obj_id: string; title: string; code: string; deleted_at: string; expired: boolean }

export default function AuditLogs() {
  const { t } = useTranslation();
  const actorTypes = t("actorTypes", { returnObjects: true }) as string[];
  const [tab, setTab] = useState<"logs" | "recycle">("logs");
  const qc = useQueryClient();
  const logs = useQuery({ queryKey: ["audit-logs"], queryFn: () => api.get<AuditLog[]>("/audit/logs?page_size=100") });
  const recycle = useQuery({ queryKey: ["recycle"], queryFn: () => api.get<RecycleItem[]>("/recycle"), enabled: tab === "recycle" });
  const restore = useMutation({
    mutationFn: (item: RecycleItem) => api.post(`/recycle/${item.obj_type_id}/${item.obj_id}/restore`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["recycle"] }),
  });

  return (
    <div className="space-y-4">
      <div className="flex gap-2">
        <Button onClick={() => setTab("logs")} className={`px-3 py-1.5 text-sm rounded ${tab === "logs" ? "bg-primary text-white" : "bg-background border"}`}>{t("audit.logs")}</Button>
        <Button onClick={() => setTab("recycle")} className={`px-3 py-1.5 text-sm rounded ${tab === "recycle" ? "bg-primary text-white" : "bg-background border"}`}>{t("audit.recycle")}</Button>
      </div>
      {tab === "logs" ? (
        <div className="bg-background rounded-lg shadow overflow-hidden">
          <Table className="w-full text-sm">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow>
                <TableHead className="text-left px-4 py-2.5">{t("audit.col.time")}</TableHead>
                <TableHead className="text-left px-4 py-2.5">{t("audit.col.category")}</TableHead>
                <TableHead className="text-left px-4 py-2.5">{t("audit.col.actor")}</TableHead>
                <TableHead className="text-left px-4 py-2.5">{t("audit.col.action")}</TableHead>
                <TableHead className="text-left px-4 py-2.5">{t("audit.col.target")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {(logs.data?.data ?? []).map((l) => (
                <TableRow key={l.id} className="border-t hover:bg-secondary">
                  <TableCell className="px-4 py-2.5 text-muted-foreground whitespace-nowrap">{fmtTime(l.time)}</TableCell>
                  <TableCell className="px-4 py-2.5">{l.category}</TableCell>
                  <TableCell className="px-4 py-2.5">{l.actor_name} <span className="text-xs text-gray-400">({actorTypes[l.actor_type - 1] ?? l.actor_type})</span></TableCell>
                  <TableCell className="px-4 py-2.5 font-mono text-xs">{l.action}</TableCell>
                  <TableCell className="px-4 py-2.5 text-muted-foreground font-mono text-xs">{l.target_type}#{(l.target_id ?? "").slice(-8)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {!logs.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">{t("audit.noLogs")}</div>}
        </div>
      ) : (
        <div className="bg-background rounded-lg shadow">
          {(recycle.data?.data ?? []).map((it) => (
            <div key={`${it.obj_type}-${it.obj_id}`} className="flex items-center justify-between px-4 py-3 border-b last:border-0 text-sm">
              <div className="flex items-center gap-2">
                <span className="text-xs text-gray-400 uppercase">{it.obj_type}</span>
                <span>{it.title}</span>
                <span className="text-xs text-gray-400">{it.deleted_at?.slice(0, 10)}{it.expired && <span className="text-destructive ml-1">已超 30 天</span>}</span>
              </div>
              <Button onClick={() => restore.mutate(it)} className="text-sm border rounded px-3 py-1 hover:bg-secondary">恢复</Button>
            </div>
          ))}
          {!recycle.data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">回收站为空（删除的数据在此保留 30 天可恢复）</div>}
        </div>
      )}
    </div>
  );
}
