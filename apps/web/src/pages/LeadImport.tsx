/** P06 线索导入向导（I5）：上传 CSV/XLSX → 列映射预览（查重：招标编号精确 + 项目名模糊〔R20〕）→ 确认导入。 */
import { Button, Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { leadImportRowSchema } from "@/lib/schemas";

interface PreviewRow {
  row: number; project_name: string; contact_name: string; contact_mobile: string;
  tender_code: string; intent_amount: number | null;
  duplicate: { lead_id: string; project_name: string; reason: string } | null;
}
interface PreviewResp { total: number; duplicates: number; rows: PreviewRow[] }

export default function LeadImport() {
  const fileRef = useRef<HTMLInputElement>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [preview, setPreview] = useState<PreviewResp | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());

  const upload = useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      const resp = await fetch(`/api/v1/leads/import/preview`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${(await import("@/stores/auth")).useAuthStore.getState().token}`,
          "X-Tenant-Id": String((await import("@/stores/auth")).useAuthStore.getState().tenantId),
        },
        body: form,
      });
      const json = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(json?.detail?.errors?.[0] ?? `HTTP ${resp.status}`);
      return json.data as PreviewResp;
    },
    onSuccess: (d) => {
      setPreview(d);
      setSelected(new Set(d.rows.filter((r) => !r.duplicate).map((r) => r.row)));
      setMsg(`解析 ${d.total} 行，命中重复 ${d.duplicates} 行（已默认排除，可勾选）`);
    },
    onError: (e) => setMsg(e instanceof Error ? e.message : "上传失败"),
  });
  const confirm = useMutation({
    mutationFn: () => {
      const picked = (preview?.rows ?? []).filter((r) => selected.has(r.row));
      // W1.3：确认导入前用共享 schema 兜底校验（与服务端 LeadCreate 同口径）。
      for (const r of picked) {
        const parsed = leadImportRowSchema.safeParse({ project_name: r.project_name, contact_mobile: r.contact_mobile });
        if (!parsed.success) {
          throw new Error(`第 ${r.row} 行：${parsed.error.issues[0]?.message ?? "数据校验失败"}`);
        }
      }
      return api.post("/leads/import/confirm", {
        rows: picked.map((r) => ({
          project_name: r.project_name, contact_name: r.contact_name, contact_mobile: r.contact_mobile,
          tender_code: r.tender_code, intent_amount: r.intent_amount,
        })),
      });
    },
    onSuccess: (r) => {
      const d = r.data as { created: number; skipped: { reason: string }[] };
      setMsg(`导入完成：新建 ${d.created} 条${d.skipped.length ? `，跳过 ${d.skipped.length} 条` : ""}`);
      setPreview(null);
    },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "导入失败"),
  });

  const toggle = (row: number) => {
    const next = new Set(selected);
    if (next.has(row)) next.delete(row); else next.add(row);
    setSelected(next);
  };

  return (
    <div className="space-y-4 max-w-4xl">
      <h2 className="text-lg font-semibold">线索导入向导 <span className="text-xs text-gray-400 font-normal">P06 · 上传 → 查重预览 → 确认导入（CSV / XLSX，≤2000 行）</span></h2>
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}

      <div className="bg-background rounded-lg shadow p-6 text-center">
        <Button onClick={() => fileRef.current?.click()} disabled={upload.isPending}
          className="bg-primary text-white rounded px-4 py-2 text-sm disabled:opacity-50">
          {upload.isPending ? "解析中…" : "📤 上传线索文件（表头需含：项目名称 / 联系人 / 手机 / 招标编号 / 金额）"}
        </Button>
        <Input ref={fileRef} type="file" accept=".csv,.xlsx" className="hidden"
          onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
        <div className="text-xs text-gray-400 mt-2">
          查重口径：招标编号精确 / 项目名前 12 字相似；公告/导入来源仅项目名称必填〔R20〕
        </div>
      </div>

      {preview && (
        <div className="bg-background rounded-lg shadow overflow-hidden">
          <div className="px-4 py-2.5 text-sm font-medium text-muted-foreground border-b flex items-center">
            预览（{preview.rows.length} 行 · 已选 {selected.size}）
            <Button disabled={selected.size === 0 || confirm.isPending} onClick={() => confirm.mutate()}
              className="ml-auto bg-primary text-white rounded px-3 py-1 text-xs disabled:opacity-50">确认导入所选</Button>
          </div>
          <Table className="w-full text-xs">
            <TableHeader className="bg-secondary text-muted-foreground">
              <TableRow>
                <TableHead className="w-8"></TableHead>
                <TableHead className="text-left px-2 py-1.5">项目名称</TableHead><TableHead className="text-left px-2 py-1.5">联系人</TableHead>
                <TableHead className="text-left px-2 py-1.5">手机</TableHead><TableHead className="text-left px-2 py-1.5">招标编号</TableHead>
                <TableHead className="text-left px-2 py-1.5">意向金额</TableHead><TableHead className="text-left px-2 py-1.5">查重</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {preview.rows.map((r) => (
                <TableRow key={r.row} className={`border-t ${r.duplicate ? "bg-red-50" : ""}`}>
                  <TableCell className="text-center">
                    <Input type="checkbox" checked={selected.has(r.row)} onChange={() => toggle(r.row)} />
                  </TableCell>
                  <TableCell className="px-2 py-1.5 font-medium">{r.project_name}</TableCell>
                  <TableCell className="px-2 py-1.5">{r.contact_name || "-"}</TableCell>
                  <TableCell className="px-2 py-1.5">{r.contact_mobile || "-"}</TableCell>
                  <TableCell className="px-2 py-1.5">{r.tender_code || "-"}</TableCell>
                  <TableCell className="px-2 py-1.5">{r.intent_amount != null ? r.intent_amount.toLocaleString() : "-"}</TableCell>
                  <TableCell className="px-2 py-1.5">
                    {r.duplicate
                      ? <span className="text-destructive">{r.duplicate.reason}：{r.duplicate.project_name}</span>
                      : <span className="text-green-700">通过</span>}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
