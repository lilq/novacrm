/** P53 通知与用量（I2 基础版）：功能开关自助管理（租户级）；用量随 P45 AI 团队页查看。 */
import { Button, Input, Textarea } from "@/components/ui";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { useTranslation } from "react-i18next";
import { useState } from "react";

interface FlagRow { tenant_id: number | null; enabled: boolean }
interface FlagsResp { [key: string]: FlagRow[] }

const FLAG_LABELS: Record<string, string> = {
  ff_daily_brief: "每日简报（工作台跟进建议）",
  ff_pool_rules: "线索/客户公海（自动回收与领取）",
  ff_rag: "知识问答（问一问 P02，混合检索）",
  ff_ai_capture: "AI 智能录入/抽取/起草（拜访记录、合同发票、话术、采集）",
  ff_tools: "AI 工具助手（Copilot：建任务/跟进/补要素，全部提案确认）",
  ff_org_roles: "组织与角色",
  ff_mobile_app: "APP 端能力",
  ff_kill_switch: "AI 全局止血（开启后所有 AI 入口暂停）",
  // I7
  ff_group: "集团账户（集团查重 / 跨子公司审批 / 集团视图）",
  ff_nl2sql: "AI 问数（P36，只读安全视图）",
  ff_memory: "记忆（AI 记住的：抽取、检索与面板）",
};

const TOGGLEABLE = ["ff_daily_brief", "ff_pool_rules", "ff_rag", "ff_ai_capture", "ff_tools", "ff_group", "ff_nl2sql", "ff_memory"];

interface Wf {
  id: string; name: string; description?: string | null; dsl: Record<string, unknown>;
  enabled: boolean; dsl_version: number; time?: string;
}
const WF_SAMPLE = JSON.stringify({
  trigger: { event: "crm.lead.created", conditions: [{ field: "payload.status", op: "eq", value: 1 }] },
  actions: [{ type: "suggestion", conclusion: "新线索待评估", next_step: "打开线索详情" }],
}, null, 2);

interface McpSrv {
  id: number; name: string; endpoint_url?: string | null; transport: string;
  scope: string[]; allowed_tools: string[]; status: string; granted: boolean;
  grant_scopes?: string[] | null; tool_allowlist?: string[] | null;
  consent_at?: string | null; health_status?: string | null;
}

/** V3-P1-7：MCP 连接 / OAuth consent / 健康。 */
function McpCard() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ["mcp-servers"],
    queryFn: () => api.get<{ items: McpSrv[]; admin: boolean }>("/mcp/servers"),
    retry: false,
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["mcp-servers"] });
  const consent = useMutation({
    mutationFn: (s: McpSrv) => api.post(`/mcp/servers/${s.id}/consent`, {
      scopes: s.scope, tool_allowlist: s.allowed_tools,
    }),
    onSuccess: () => { setMsg("已授权（scopes/工具 allowlist = 平台预审面子集）"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "授权失败"),
  });
  const revoke = useMutation({
    mutationFn: (s: McpSrv) => api.del(`/mcp/servers/${s.id}/consent`),
    onSuccess: () => { setMsg("已撤销"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "撤销失败"),
  });
  const health = useMutation({
    mutationFn: (s: McpSrv) => api.post<{ health: string }>(`/mcp/servers/${s.id}/health`, {}),
    onSuccess: (d) => { setMsg(`健康检查：${d.data.health}`); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "健康检查失败"),
  });
  const oauth = useMutation({
    mutationFn: (s: McpSrv) => api.post<{ authorization_url: string; state: string }>(
      `/mcp/servers/${s.id}/oauth/start`, {}),
    onSuccess: async (d) => {
      setMsg("已生成授权链接");
      window.open(d.data.authorization_url, "_blank", "noopener");
      const code = window.prompt("完成授权后粘贴回调 code（可留空；留空仅登记 consent）");
      if (code !== null) {
        try {
          await api.post("/mcp/oauth/callback", { state: d.data.state, code: code || null });
          setMsg("OAuth 回调已完成（随后请点「授权」确认工具 allowlist）");
          refresh();
        } catch (e) {
          setMsg(e instanceof ApiError ? e.message : "OAuth 回调失败");
        }
      }
    },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "OAuth 发起失败"),
  });
  const data = list.data?.data;
  if (list.isError) return null;  // 非成员/未开：不展示
  return (
    <div className="bg-background rounded-lg shadow p-4 space-y-3 text-sm">
      <div>
        <div className="font-medium">MCP 连接 <span className="text-xs text-gray-400 font-normal">V3-P1-7 · 平台预审 + 租户授权 + 健康</span></div>
        <div className="text-xs text-gray-400 mt-0.5">未授权调用 = 0；工具 allowlist 空 = 全拒（fail-closed）。</div>
      </div>
      {(data?.items ?? []).map((s) => (
        <div key={s.id} className="rounded border border-border p-2">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="font-medium">{s.name}</span>
            <span className={`text-xs rounded px-1.5 py-0.5 ${s.status === "approved" ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700"}`}>{s.status}</span>
            <span className={`text-xs rounded px-1.5 py-0.5 ${s.granted ? "bg-blue-100 text-blue-700" : "bg-secondary text-muted-foreground"}`}>{s.granted ? "已授权" : "未授权"}</span>
            <span className="text-xs text-gray-400">健康：{s.health_status ?? "unknown"}</span>
            {data?.admin && (
              <div className="ml-auto flex gap-2">
                <Button className="border rounded px-2 py-0.5 text-xs" onClick={() => oauth.mutate(s)}>OAuth</Button>
                {s.granted ? (
                  <Button className="border rounded px-2 py-0.5 text-xs text-destructive" onClick={() => revoke.mutate(s)}>撤销</Button>
                ) : (
                  <Button className="border rounded px-2 py-0.5 text-xs" onClick={() => consent.mutate(s)}>授权</Button>
                )}
                <Button className="border rounded px-2 py-0.5 text-xs" onClick={() => health.mutate(s)}>健康</Button>
              </div>
            )}
          </div>
          <div className="text-xs text-gray-400 mt-1">scopes：{s.scope.join("/") || "—"} · 工具：{s.allowed_tools.join("/") || "—"}</div>
          {data?.admin && <McpAgentGrant serverId={s.id} scopes={s.scope} />}
        </div>
      ))}
      {!(data?.items ?? []).length && <div className="text-xs text-gray-400">暂无已预审的 MCP server</div>}
      {msg && <div className="text-xs text-muted-foreground">{msg}</div>}
    </div>
  );
}


/** CC14：MCP per-agent 授权（Agent 只能调用被授权的 server/scope）。 */
function McpAgentGrant({ serverId, scopes }: { serverId: number; scopes: string[] }) {
  const qc = useQueryClient();
  const [agent, setAgent] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const grants = useQuery({
    queryKey: ["mcp-agent-grants", serverId],
    queryFn: () => api.get<{ grants: { agent_id: string; scopes: string[]; active: boolean }[] }>(`/mcp/servers/${serverId}/agent-grants`),
    retry: false,
  });
  const grant = useMutation({
    mutationFn: () => api.post(`/mcp/servers/${serverId}/agent-grants`, {
      agent_id: agent.trim(), scopes: scopes.length ? scopes : ["tools"],
    }),
    onSuccess: () => { setAgent(""); setErr(null); void qc.invalidateQueries({ queryKey: ["mcp-agent-grants", serverId] }); },
    onError: (e) => setErr(e instanceof ApiError ? e.message : "授权失败"),
  });
  const revoke = useMutation({
    mutationFn: (a: string) => api.del(`/mcp/servers/${serverId}/agent-grants/${a}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["mcp-agent-grants", serverId] }),
    onError: (e) => setErr(e instanceof ApiError ? e.message : "撤销失败"),
  });
  return (
    <div className="mt-1 border-t pt-1 space-y-1">
      <div className="text-xs text-gray-400">Agent 授权（per-agent，缺失即拒绝）</div>
      <div className="flex gap-1 items-center">
        <Input className="border rounded px-2 py-0.5 text-xs" placeholder="agent_id" value={agent}
          onChange={(e) => setAgent(e.target.value)} />
        <Button className="border rounded px-2 py-0.5 text-xs" disabled={!agent.trim() || grant.isPending}
          onClick={() => grant.mutate()}>授予</Button>
      </div>
      {(grants.data?.data.grants ?? []).map((g) => (
        <div key={g.agent_id} className="flex items-center gap-2 text-xs">
          <span className="font-mono">{g.agent_id}</span>
          <span className="text-gray-400">{g.scopes.join("/")} · {g.active ? "有效" : "已撤销"}</span>
          {g.active && <Button variant="link" className="text-xs ml-auto" onClick={() => revoke.mutate(g.agent_id)}>撤销</Button>}
        </div>
      ))}
      {err && <div className="text-xs text-destructive">{err}</div>}
    </div>
  );
}

/** V3-P1-4：租户 AI Action 工作流（管理员）。 */
function WorkflowCard() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [dsl, setDsl] = useState(WF_SAMPLE);
  const list = useQuery({
    queryKey: ["workflows"],
    queryFn: () => api.get<{ items: Wf[] }>("/ai/workflows"),
    retry: false,
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["workflows"] });
  const create = useMutation({
    mutationFn: () => api.post("/ai/workflows", {
      name: name.trim(), dsl: JSON.parse(dsl),
    }),
    onSuccess: () => { setMsg("工作流已创建"); setName(""); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "创建失败（检查 DSL JSON）"),
  });
  const toggle = useMutation({
    mutationFn: (w: Wf) => api.put(`/ai/workflows/${w.id}`, {
      name: w.name, description: w.description, dsl: w.dsl, enabled: !w.enabled,
    }),
    onSuccess: () => { setMsg("状态已更新"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "操作失败"),
  });
  const run = useMutation({
    mutationFn: (id: string) => api.post<{ status: string }>(`/ai/workflows/${id}/run`, { payload: {} }),
    onSuccess: (d) => { setMsg(`已运行：${d.data.status}`); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "运行失败"),
  });
  const del = useMutation({
    mutationFn: (id: string) => api.del(`/ai/workflows/${id}`),
    onSuccess: () => { setMsg("已删除"); refresh(); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "删除失败"),
  });
  if (list.isError) {
    return <div className="bg-background rounded-lg shadow p-4 text-sm text-gray-400">AI 工作流仅租户管理员可见</div>;
  }
  return (
    <div className="bg-background rounded-lg shadow p-4 space-y-3 text-sm">
      <div>
        <div className="font-medium">AI 工作流 <span className="text-xs text-gray-400 font-normal">V3-P1-4 · 条件 → 通知/建任务 Plan/建议卡</span></div>
        <div className="text-xs text-gray-400 mt-0.5">DSL 只允许白名单动作；建任务仍走 Plan（人确认）。</div>
      </div>
      {(list.data?.data?.items ?? []).map((w) => (
        <div key={w.id} className="rounded border border-border p-2">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="font-medium">{w.name}</span>
            <span className={`text-xs rounded px-1.5 py-0.5 ${w.enabled ? "bg-green-100 text-green-700" : "bg-secondary text-muted-foreground"}`}>
              {w.enabled ? "启用" : "停用"}
            </span>
            <span className="text-xs text-gray-400">v{w.dsl_version}</span>
            <div className="ml-auto flex gap-2">
              <Button className="border rounded px-2 py-0.5 text-xs" onClick={() => toggle.mutate(w)}>{w.enabled ? "停用" : "启用"}</Button>
              <Button className="border rounded px-2 py-0.5 text-xs" onClick={() => run.mutate(w.id)}>运行</Button>
              <Button className="border rounded px-2 py-0.5 text-xs text-destructive" onClick={() => del.mutate(w.id)}>删除</Button>
            </div>
          </div>
          <pre className="text-xs bg-secondary rounded p-1 mt-1 overflow-auto max-h-24">{JSON.stringify(w.dsl, null, 2)}</pre>
        </div>
      ))}
      {!(list.data?.data?.items ?? []).length && <div className="text-xs text-gray-400">还没有工作流</div>}
      <div className="flex flex-wrap gap-2 items-start">
        <Input className="border rounded px-2 py-1 text-sm" placeholder="工作流名称" value={name} maxLength={128}
          onChange={(e) => setName(e.target.value)} />
        <Button className="bg-primary text-white rounded px-3 py-1 text-sm disabled:opacity-50"
          disabled={name.trim().length < 2 || create.isPending} onClick={() => create.mutate()}>新建</Button>
      </div>
      <Textarea className="w-full border rounded p-2 text-xs font-mono" rows={8} value={dsl}
        onChange={(e) => setDsl(e.target.value)} />
      {msg && <div className="text-xs text-muted-foreground">{msg}</div>}
    </div>
  );
}

export default function Settings() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const flags = useQuery({ queryKey: ["flags"], queryFn: () => api.get<FlagsResp>("/flags") });

  const setFlag = useMutation({
    mutationFn: (p: { flag_key: string; enabled: boolean }) => api.post("/flags/set", p),
    onSuccess: () => {
      setMsg(null);
      void qc.invalidateQueries({ queryKey: ["flags"] });
    },
    onError: (e) => setMsg(e instanceof ApiError ? `操作失败：${e.message}` : "操作失败"),
  });

  const data = flags.data?.data ?? {};
  const isOn = (key: string) => (data[key] ?? []).some((r) => r.enabled);

  return (
    <div className="space-y-4 max-w-2xl">
      <h2 className="text-lg font-semibold">{t("settings.title")}</h2>
      {msg && <div className="text-sm text-destructive bg-red-50 rounded px-3 py-2">{msg}</div>}
      <div className="bg-background rounded-lg shadow divide-y">
        {Object.entries(FLAG_LABELS).map(([key, label]) => {
          const on = isOn(key);
          const toggleable = TOGGLEABLE.includes(key) || key === "ff_kill_switch";
          return (
            <div key={key} className="flex items-center justify-between px-4 py-3 text-sm">
              <div>
                <div className="font-medium">{label}</div>
                <div className="text-xs text-gray-400 mt-0.5">
                  {key} · {on ? "已开启" : "已关闭"}
                  {!toggleable && "（随迭代自动生效，不可在此切换）"}
                  {key === "ff_kill_switch" && "（影响全部 AI 入口，业务读写不受影响）"}
                </div>
              </div>
              {toggleable && (
                <Button
                  onClick={() => setFlag.mutate({ flag_key: key, enabled: !on })}
                  disabled={setFlag.isPending}
                  className={`w-12 h-6 rounded-full relative transition-colors ${on ? "bg-primary" : "bg-input"}`}
                  aria-label={label}
                >
                  <span className={`absolute top-0.5 w-5 h-5 bg-background rounded-full transition-all ${on ? "left-6" : "left-0.5"}`} />
                </Button>
              )}
            </div>
          );
        })}
      </div>
      <WorkflowCard />
      <McpCard />
      <div className="text-xs text-gray-400">
        {t("settings.hint")}
      </div>
    </div>
  );
}
