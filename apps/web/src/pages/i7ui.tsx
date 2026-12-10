/** I7 页面共用小件：统一的表头/单元格类名、提示条、徽标、宽弹窗与错误回执。
 *
 * 项目没有组件库（Tailwind + 手写类名），这里只收敛重复的类名与回执逻辑，不引入新依赖。 */
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { useState, type ReactNode } from "react";
import { ApiError } from "@/api/client";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Badge as UiBadge } from "@/components/ui/badge";

export const TH = "text-left px-4 py-2.5 font-normal";
export const TD = "px-4 py-2.5";
// 阶段 1.4：常量值改走语义 token（值 = 迁移前实测色值），27 个消费页零改动即纳入设计系统。
export const BTN = "bg-primary text-primary-foreground rounded px-3 py-1.5 text-sm hover:bg-primary/90 disabled:opacity-50";
export const BTN_PLAIN = "border border-border rounded px-3 py-1.5 text-sm hover:bg-secondary disabled:opacity-50";
export const BTN_DANGER = "border border-destructive/40 text-destructive rounded px-3 py-1.5 text-sm hover:bg-red-50 disabled:opacity-50";
export const INPUT = "border border-input bg-background rounded px-2 py-1.5 text-sm";
export const CARD = "bg-card text-card-foreground rounded-lg shadow";

export const errMsg = (e: unknown, fallback: string): string => (e instanceof ApiError ? e.message : fallback);

/** 操作回执：成功蓝条 / 失败红条；文案优先取服务端可读 message（TOOLS §4 可读回执）。 */
export function useMsg() {
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  return {
    msg,
    ok: (text: string) => setMsg({ kind: "ok", text }),
    err: (e: unknown, fallback: string) => setMsg({ kind: "err", text: errMsg(e, fallback) }),
    clear: () => setMsg(null),
  };
}
export type Msg = ReturnType<typeof useMsg>["msg"];

export function Notice({ msg }: { msg: Msg }) {
  if (!msg) return null;
  return (
    <div className={`text-sm rounded px-3 py-2 ${msg.kind === "ok" ? "text-blue-700 bg-blue-50" : "text-red-700 bg-red-50"}`}>
      {msg.text}
    </div>
  );
}

export type Tone = "gray" | "green" | "amber" | "red" | "blue";
/** tone → 原子 tone 的映射（阶段 1.4）：色阶不变，只是实现改由 `components/ui/badge` 统一维护。 */
const TONE_ALIAS = {
  gray: "neutral", green: "success", amber: "warning", red: "danger", blue: "info",
} as const;

export function Badge({ tone = "gray", children }: { tone?: Tone; children: ReactNode }) {
  return <UiBadge tone={TONE_ALIAS[tone]}>{children}</UiBadge>;
}

export function PageHead({ page, title, desc, right }: { page: string; title: string; desc?: string; right?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div>
        <h2 className="text-lg font-semibold">
          {title} <span className="text-xs text-gray-400 font-normal">{page}</span>
        </h2>
        {desc && <div className="text-xs text-muted-foreground mt-1 max-w-3xl">{desc}</div>}
      </div>
      {right && <div className="flex gap-2 items-center shrink-0">{right}</div>}
    </div>
  );
}

export function WideModal({ title, children, onClose, width = "max-w-2xl" }: {
  title: string; children: ReactNode; onClose: () => void; width?: string;
}) {
  // W1.1：迁移到设计系统 Dialog（Radix 底座）——对外 props 不变，消费方无需改动。
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className={width} aria-describedby={undefined}>
        <DialogTitle>{title}</DialogTitle>
        <div className="space-y-3">{children}</div>
      </DialogContent>
    </Dialog>
  );
}

export function Panel({ title, right, children }: { title: string; right?: ReactNode; children: ReactNode }) {
  return (
    <div className={CARD}>
      <div className="flex items-center justify-between px-4 py-3 border-b">
        <div className="text-sm font-medium">{title}</div>
        {right}
      </div>
      {children}
    </div>
  );
}

export function Empty({ text = "暂无数据" }: { text?: string }) {
  return <div className="p-8 text-sm text-gray-400 text-center">{text}</div>;
}

/** 金额：服务端的 Decimal 以字符串传输，这里只做展示格式化（不做浮点运算）。 */
export const money = (v: string | number | null | undefined): string =>
  v === null || v === undefined || v === "" ? "-" : Number(v).toLocaleString("zh-CN", { maximumFractionDigits: 2 });

/** 目标周期：年 / 季度 / 月（服务端 _PERIOD：YYYY | YYYY-Qn | YYYY-MM）。 */
export function PeriodPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const y = value.slice(0, 4);
  const kind = value.length === 4 ? "y" : value.includes("Q") ? "q" : "m";
  const now = new Date();
  const year = y || String(now.getFullYear());
  return (
    <div className="flex gap-1 text-sm">
      <NativeSelect className={INPUT} value={kind} onChange={(e) => {
        if (e.target.value === "y") onChange(year);
        else if (e.target.value === "q") onChange(`${year}-Q${Math.floor(now.getMonth() / 3) + 1}`);
        else onChange(`${year}-${String(now.getMonth() + 1).padStart(2, "0")}`);
      }}>
        <option value="y">年度</option>
        <option value="q">季度</option>
        <option value="m">月度</option>
      </NativeSelect>
      <Input className={`${INPUT} w-20`} value={year} onChange={(e) => {
        const yy = e.target.value.replace(/\D/g, "").slice(0, 4);
        if (kind === "y") onChange(yy);
        else if (kind === "q") onChange(`${yy}${value.slice(4)}`);
        else onChange(`${yy}${value.slice(4)}`);
      }} placeholder="YYYY" />
      {kind === "q" && (
        <NativeSelect className={INPUT} value={value.slice(5)} onChange={(e) => onChange(`${year}-${e.target.value}`)}>
          {["Q1", "Q2", "Q3", "Q4"].map((q) => <option key={q} value={q}>{q}</option>)}
        </NativeSelect>
      )}
      {kind === "m" && (
        <NativeSelect className={INPUT} value={value.slice(5)} onChange={(e) => onChange(`${year}-${e.target.value}`)}>
          {Array.from({ length: 12 }, (_, i) => String(i + 1).padStart(2, "0")).map((m) => <option key={m} value={m}>{m}月</option>)}
        </NativeSelect>
      )}
    </div>
  );
}

/** 带鉴权头的文件下载（api.get 只解 JSON；导出类接口返回二进制）。错误时读 JSON 回执，不落一个损坏的文件。 */
export async function downloadWithAuth(path: string, filename: string, token: string | null, tenantId: string | null): Promise<void> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (tenantId) headers["X-Tenant-Id"] = String(tenantId);
  const resp = await fetch(`/api/v1${path}`, { headers });
  if (!resp.ok) {
    const j = await resp.json().catch(() => ({}));
    const d = j?.detail ?? j;
    throw new ApiError(d?.code ?? "COMMON.INTERNAL", resp.status, j, (Array.isArray(d?.errors) && d.errors[0]) || d?.message);
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
