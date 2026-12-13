/** CC15/CC19 端点运营面板：供应商预设、测速、配置签名快照与回滚建议。
 * 不直接改路由 YAML（配置即代码）；快照/回滚用于审计与发布前对比。 */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Input } from "@/components/ui";
import { api, ApiError } from "@/api/client";

interface Preset { preset: string; name: string; provider: string; serving: string; ctx_window: number }
interface Version { version: number; etag: string; active: boolean; created_at: string | null; created_by: number | null }

export function AiEndpointOpsPanel() {
  const qc = useQueryClient();
  const [endpointId, setEndpointId] = useState("");
  const [routeKey, setRouteKey] = useState("chat.assistant");
  const [approver, setApprover] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [speed, setSpeed] = useState<Record<string, unknown> | null>(null);
  const [yaml, setYaml] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ chosen: string; candidates: { endpoint_id: string; serving?: string; ctx_window?: number; data_class_max?: number }[] } | null>(null);

  const presets = useQuery({ queryKey: ["endpoint-presets"],
    queryFn: () => api.get<{ presets: Preset[] }>("/ai/gov/endpoint-presets"), retry: false });
  const config = useQuery({ queryKey: ["managed-endpoint-config"],
    queryFn: () => api.get<{ active: { version: number; etag: string } | null; versions: Version[] }>("/ai/gov/managed-config/endpoint_config"),
    retry: false });
  const test = useMutation({
    mutationFn: () => api.post<Record<string, unknown>>(`/ai/gov/endpoints/${endpointId.trim()}/speed-test`, {}),
    onSuccess: (r) => { setSpeed(r.data); setMsg("测速完成（仅运营参考，不改路由）"); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "测速失败"),
  });
  const snap = useMutation({
    mutationFn: () => api.post<{ version: number; etag: string }>("/ai/gov/endpoint-config/snapshot", {}),
    onSuccess: (r) => { setMsg(`已生成配置快照 v${r.data.version}（${r.data.etag}）`); void qc.invalidateQueries({ queryKey: ["managed-endpoint-config"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "快照失败"),
  });
  const rollback = useMutation({
    mutationFn: (version: number) => api.post(`/ai/gov/managed-config/endpoint_config/rollback`, {
      version, approved_by: Number(approver) || null,
    }),
    onSuccess: (_r, v) => { setMsg(`已回滚到配置 v${v}（生成新 active 版本）`); void qc.invalidateQueries({ queryKey: ["managed-endpoint-config"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "回滚失败"),
  });
  const previewRoute = useMutation({
    mutationFn: () => api.get<typeof preview>(`/ai/gov/route-preview/${encodeURIComponent(routeKey.trim())}`),
    onSuccess: (r) => { setPreview(r.data); setMsg("路由预览已更新（不改路由）"); },
    onError: (e) => { setPreview(null); setMsg(e instanceof ApiError ? e.message : "路由预览失败"); },
  });
  const exportYaml = useMutation({
    mutationFn: () => api.get<{ yaml: string; count: number }>("/ai/gov/endpoints/export"),
    onSuccess: (r) => { setYaml(r.data.yaml); setMsg(`已导出 ${r.data.count} 个端点的 YAML（不含密钥）`); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "导出失败"),
  });

  return (
    <div className="bg-background rounded-lg shadow p-4 space-y-3 text-sm">
      <div className="font-medium">端点运营（CC15/CC19）</div>
      {msg && <div className="text-xs text-blue-700 bg-blue-50 rounded px-2 py-1.5">{msg}</div>}
      <div className="flex flex-wrap gap-2 items-center">
        <span className="text-xs text-muted-foreground">测速端点</span>
        <Input className="border rounded px-2 py-1 text-xs" placeholder="endpoint_id" value={endpointId}
          onChange={(e) => setEndpointId(e.target.value)} />
        <Button className="rounded border px-2 py-1 text-xs" disabled={!endpointId.trim() || test.isPending}
          onClick={() => test.mutate()}>测速</Button>
        <Button className="rounded border px-2 py-1 text-xs" disabled={snap.isPending}
          onClick={() => snap.mutate()}>生成配置快照</Button>
      </div>
      {speed && <pre className="bg-secondary rounded p-2 text-xs whitespace-pre-wrap">{JSON.stringify(speed, null, 2)}</pre>}
      <div className="flex flex-wrap gap-2 items-center">
        <span className="text-xs text-muted-foreground">路由预览</span>
        <Input className="border rounded px-2 py-1 text-xs" placeholder="route_key" value={routeKey}
          onChange={(e) => setRouteKey(e.target.value)} />
        <Button className="rounded border px-2 py-1 text-xs" disabled={!routeKey.trim() || previewRoute.isPending}
          onClick={() => previewRoute.mutate()}>预览候选</Button>
        <Button className="rounded border px-2 py-1 text-xs" disabled={exportYaml.isPending}
          onClick={() => exportYaml.mutate()}>导出 YAML</Button>
      </div>
      {preview && (
        <div className="text-xs space-y-0.5">
          <div className="text-muted-foreground">首选：<span className="font-mono">{preview.chosen}</span></div>
          {preview.candidates.map((c, i) => (
            <div key={c.endpoint_id} className="text-muted-foreground">
              {i + 1}. <span className="font-mono">{c.endpoint_id}</span>
              {c.serving ? ` · ${c.serving}` : ""}{c.ctx_window ? ` · ctx ${c.ctx_window}` : ""}
              {c.data_class_max != null ? ` · L${c.data_class_max}` : ""}
            </div>
          ))}
        </div>
      )}
      {yaml && <pre className="bg-secondary rounded p-2 text-xs whitespace-pre-wrap max-h-56 overflow-auto">{yaml}</pre>}
      <div className="text-xs text-muted-foreground">供应商预设（模板，不直接改配置）：</div>
      <div className="flex flex-wrap gap-2">
        {(presets.data?.data.presets ?? []).map((p) => (
          <span key={p.preset} className="rounded border px-2 py-1 text-xs">{p.name} · {p.serving} · {p.ctx_window}</span>
        ))}
      </div>
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        配置版本（签名快照；回滚需第二确认人 approved_by + step-up）：
        <Input className="border rounded px-2 py-1 text-xs w-32" placeholder="approved_by"
          value={approver} onChange={(e) => setApprover(e.target.value)} />
      </div>
      {(config.data?.data.versions ?? []).slice(0, 8).map((v) => (
        <div key={v.version} className="flex items-center gap-2 text-xs border-t pt-1">
          <span className="font-mono">v{v.version}</span>
          <span className="text-gray-400">{v.etag}</span>
          {v.active && <span className="text-green-700">active</span>}
          <span className="text-gray-400 ml-auto">{v.created_at ? v.created_at.slice(0, 16).replace("T", " ") : "-"}</span>
          {!v.active && <Button className="rounded border px-2 py-0.5"
            disabled={rollback.isPending || !approver.trim()}
            onClick={() => rollback.mutate(v.version)}>回滚</Button>}
        </div>
      ))}
      {!config.isLoading && !(config.data?.data.versions ?? []).length && (
        <div className="text-xs text-gray-400">暂无配置快照（点「生成配置快照」创建首个签名版本）</div>
      )}
    </div>
  );
}
