/** P35 报表中心（I7，PRD §5.6）：内置报表（按数据权限过滤）+ Excel 导出（≤200 行；导出动作进审计）。 */
import { Button, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { useAuthStore } from "@/stores/auth";
import { useMe, isTenantAdmin } from "@/hooks/useMe";
import { BTN_PLAIN, CARD, Notice, PageHead, PeriodPicker, TD, TH, downloadWithAuth, errMsg, money, useMsg } from "./i7ui";
import AiReportsSection from "./AiReportsSection";

interface Report { key: string; name: string }
interface ReportData {
  key: string;
  columns: [string, string][];
  rows: Record<string, unknown>[];
  truncated: boolean;
  summary: Record<string, unknown> | null;
  time: string;
}

const SUMMARY_LABELS: Record<string, string> = {
  from: "起点", to: "终点", total: "合计", amount: "金额", won: "中标数", won_amount: "中标金额", win_rate_of_closed: "已结束项目赢单率",
};

export default function Reports() {
  const me = useMe();
  const m = useMsg();
  const { token, tenantId } = useAuthStore();
  const [key, setKey] = useState("funnel");
  const [period, setPeriod] = useState(String(new Date().getFullYear()));
  const [mode, setMode] = useState<"builtin" | "ai">("builtin");
  const index = useQuery({ queryKey: ["reports"], queryFn: () => api.get<Report[]>("/reports") });
  const report = useQuery({
    queryKey: ["report", key, period],
    queryFn: () => api.get<ReportData>(`/reports/${key}?period=${encodeURIComponent(period)}`),
  });
  const canExport = !!me.data && (isTenantAdmin(me.data) || me.data.roles.includes("sales_manager"));
  const d = report.data?.data;

  const exportXlsx = async () => {
    try {
      await downloadWithAuth(`/reports/${key}/export?period=${encodeURIComponent(period)}`, `${key}-${period}.xlsx`, token, tenantId);
      m.ok("已导出 Excel（导出动作已记入审计日志）");
    } catch (e) {
      m.err(e, "导出失败");
    }
  };

  const cell = (col: string, v: unknown) => {
    if (v === null || v === undefined) return "-";
    if (typeof v === "number" || (typeof v === "string" && /^\d+(\.\d+)?$/.test(v) && !/^\d{4}-\d{2}/.test(v))) {
      return /amount|planned|actual|won_amount|money/i.test(col) ? money(String(v)) : String(v);
    }
    return String(v);
  };

  return (
    <div className="space-y-4">
      <PageHead page="P35" title={mode === "ai" ? "AI 经营周报" : "报表中心"} desc={mode === "ai" ? "报告制品：事实包 + 版本 + 复核 + 发布台账；缺数据显式降级。" : "内置报表只统计你数据范围内的数据；目标达成见 P24 达成看板。需要自由提问请用 AI 问数。"}
        right={<><Button className={BTN_PLAIN} onClick={() => setMode(mode === "ai" ? "builtin" : "ai")}>{mode === "ai" ? "返回内置报表" : "AI 经营周报"}</Button>{mode === "builtin" && <PeriodPicker value={period} onChange={setPeriod} />}<Link to="/ask-data" className="text-sm text-primary underline">AI 问数</Link></>} />
      <Notice msg={m.msg} />
      {mode === "ai" ? (
        <AiReportsSection canManage={!!me.data && isTenantAdmin(me.data)} />
      ) : (
      <div className="flex gap-4 items-start">
        <div className={`${CARD} p-2 w-48 shrink-0 space-y-1`}>
          {(index.data?.data ?? []).map((r) => (
            <Button key={r.key} onClick={() => setKey(r.key)}
              className={`w-full text-left px-3 py-2 rounded text-sm ${r.key === key ? "bg-primary text-white" : "hover:bg-secondary"}`}>
              {r.name}
            </Button>
          ))}
        </div>
        <div className="flex-1 space-y-3 min-w-0">
          {report.isError && <Notice msg={{ kind: "err", text: errMsg(report.error, "报表加载失败") }} />}
          {d && (
            <div className={`${CARD} overflow-hidden`}>
              <div className="flex items-center justify-between px-4 py-3 border-b text-sm">
                <div>
                  <span className="font-medium">{(index.data?.data ?? []).find((r) => r.key === key)?.name ?? key}</span>
                  <span className="text-xs text-gray-400 ml-2">{period} · {d.rows.length} 行 · 生成于 {new Date(d.time).toLocaleString("zh-CN")}</span>
                  {d.truncated && <span className="text-xs text-amber-600 ml-2">已达导出上限（200 行），请收窄周期</span>}
                </div>
                {canExport && <Button className={BTN_PLAIN} onClick={exportXlsx}>导出 Excel</Button>}
              </div>
              <div className="overflow-auto">
                <Table className="w-full text-sm">
                  <TableHeader className="bg-secondary text-muted-foreground">
                    <TableRow>{d.columns.map(([c, label]) => <TableHead key={c} className={TH}>{label}</TableHead>)}</TableRow>
                  </TableHeader>
                  <TableBody>
                    {d.rows.map((row, i) => (
                      <TableRow key={i} className="border-t">
                        {d.columns.map(([c]) => <TableCell key={c} className={TD}>{cell(c, row[c])}</TableCell>)}
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
                {!d.rows.length && <div className="p-8 text-sm text-gray-400 text-center">{period} 没有数据</div>}
              </div>
              {d.summary && Object.keys(d.summary).length > 0 && (
                <div className="px-4 py-2 text-xs text-muted-foreground border-t bg-secondary">
                  汇总：{Object.entries(d.summary).filter(([, v]) => v !== null).map(([k, v]) => `${SUMMARY_LABELS[k] ?? k} ${v}`).join(" · ")}
                </div>
              )}
            </div>
          )}
          {!canExport && <div className="text-xs text-gray-400">导出 Excel 仅限租户管理员/销售经理。</div>}
        </div>
      </div>
      )}
    </div>
  );
}
