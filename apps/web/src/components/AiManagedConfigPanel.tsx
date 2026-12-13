/** CC19 托管配置（治理台）：scope 版本/签名状态、发布快照、回滚（step-up + 第二确认人）。
 * 只覆盖 AI 开关/端点路由/权重；不覆盖业务规则与权限表。配置应用仍由发布流程消费。 */
import { Button, Input, NativeSelect, Textarea } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";

interface Version { version: number; etag: string; active: boolean; created_by: number | null; created_at: string | null }
interface Resp { active: { version: number; etag: string; payload?: Record<string, unknown> } | null; versions: Version[] }

const SCOPES = [
  ["ai_flags", "AI 开关默认值"],
  ["endpoint_config", "端点配置"],
  ["route_weights", "路由权重"],
  ["kill_switch", "止血状态"],
];

export function AiManagedConfigPanel() {
  const qc = useQueryClient();
  const [scope, setScope] = useState("ai_flags");
  const [payload, setPayload] = useState('{\n  "flags": {}\n}');
  const [approver, setApprover] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const cfg = useQuery({
    queryKey: ["managed-config", scope],
    queryFn: () => api.get<Resp>(`/ai/gov/managed-config/${scope}`),
    retry: false,
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["managed-config", scope] });
  const publish = useMutation({
    mutationFn: () => api.post<{ version: number; etag: string }>(`/ai/gov/managed-config/${scope}`, {
      payload: JSON.parse(payload),
    }),
    onSuccess: (r) => { setMsg(`已发布 v${r.data.version}（${r.data.etag}）；启用需后续发布流程消费`); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "发布失败（检查 JSON/schema/敏感键）"),
  });
  const rollback = useMutation({
    mutationFn: (version: number) => api.post(`/ai/gov/managed-config/${scope}/rollback`, {
      version, approved_by: Number(approver) || null,
    }),
    onSuccess: (_r, v) => { setMsg(`已回滚到 v${v}（生成新 active 版本）`); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "回滚失败（需第二确认人 + step-up）"),
  });
  const active = cfg.data?.data.active;
  return (
    <div className="bg-background rounded-lg shadow p-4 space-y-3 text-sm">
      <div className="flex items-center gap-2">
        <span className="font-medium">托管配置（CC19 签名快照 / 版本 / 回滚）</span>
        <NativeSelect className="border rounded px-2 py-1 text-xs ml-auto" value={scope}
          onChange={(e) => { setScope(e.target.value); setMsg(null); }}>
          {SCOPES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </NativeSelect>
      </div>
      <div className="text-xs text-muted-foreground">
        active：{active ? `v${active.version} · ${active.etag}` : "无（尚未发布签名快照）"}
      </div>
      <Textarea className="border rounded p-2 text-xs font-mono w-full" rows={5}
        value={payload} onChange={(e) => setPayload(e.target.value)} />
      <div className="flex flex-wrap gap-2 items-center">
        <Button className="rounded border px-2 py-1 text-xs" disabled={publish.isPending}
          onClick={() => publish.mutate()}>发布快照（step-up）</Button>
        <span className="text-xs text-gray-400">回滚需第二确认人：</span>
        <Input className="border rounded px-2 py-1 text-xs w-28" placeholder="approved_by"
          value={approver} onChange={(e) => setApprover(e.target.value)} />
      </div>
      <div className="space-y-1">
        {(cfg.data?.data.versions ?? []).slice(0, 8).map((v) => (
          <div key={v.version} className="flex items-center gap-2 text-xs border-t pt-1">
            <span className="font-mono">v{v.version}</span>
            <span className="text-gray-400">{v.etag}</span>
            {v.active && <span className="text-green-700">active</span>}
            <span className="text-gray-400 ml-auto">{v.created_at ? fmtTime(v.created_at) : "-"}</span>
            {!v.active && (
              <Button className="rounded border px-2 py-0.5" disabled={rollback.isPending}
                onClick={() => rollback.mutate(v.version)}>回滚</Button>
            )}
          </div>
        ))}
      </div>
      {cfg.isError && <div className="text-xs text-amber-700">托管配置仅租户管理员可见</div>}
      {msg && <div className="text-xs text-muted-foreground">{msg}</div>}
    </div>
  );
}
