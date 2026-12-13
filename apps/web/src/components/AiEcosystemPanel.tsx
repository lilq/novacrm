/** CC12/CC13/CC16 生态与运维面板（PC）：技能包市场、生命周期 Hook、Agent 任务板。
 * 与移动端同接口；平台治理动作（安装/启用/认领）仍受服务端四源与管理员权限约束。 */
import { Button, Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";

interface PackageRow {
  package_id: string; name: string; author: string; status: string;
  latest_version: string | null; platform: boolean; installed: boolean;
  installed_version: string | null;
}
interface HookRow {
  name: string; event: string; registered: boolean; enabled: boolean; timeout_ms: number | null;
}
interface TaskRow {
  task_id: string; task_key: string; role: string; skill_id: string; status: string;
  priority: number; attempts: number; lease_owner: string | null; error: string | null;
}

export function AiEcosystemPanel() {
  const qc = useQueryClient();
  const [agentId, setAgentId] = useState("a1_lead");
  const [taskKey, setTaskKey] = useState("");
  const [role, setRole] = useState("a1_lead");
  const [skillId, setSkillId] = useState("lead.evaluate");
  const [runId, setRunId] = useState("");
  const [drafts, setDrafts] = useState<{ name: string; storage_key: string }[]>([]);
  const [msg, setMsg] = useState<string | null>(null);

  const packages = useQuery({ queryKey: ["ai-packages"],
    queryFn: () => api.get<{ enabled: boolean; packages: PackageRow[] }>("/ai/packages") });
  const hooks = useQuery({ queryKey: ["ai-hooks"],
    queryFn: () => api.get<{ hooks: HookRow[] }>("/ai/hooks") });
  const tasks = useQuery({ queryKey: ["ai-task-board"],
    queryFn: () => api.get<{ enabled: boolean; tasks: TaskRow[] }>("/ai/tasks?limit=20") });
  const recentDrafts = useQuery({ queryKey: ["ai-workspace-all"],
    queryFn: () => api.get<{ enabled: boolean; drafts: { run_id: string; name: string; storage_key: string; created_at?: string }[] }>("/ai/workspaces") });

  const install = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "install" | "uninstall" | "rollback" }) =>
      api.post(`/ai/packages/${id}/${action}`, {}),
    onSuccess: (_r, v) => {
      setMsg(`技能包 ${v.id}：${v.action} 已提交`);
      void qc.invalidateQueries({ queryKey: ["ai-packages"] });
    },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "技能包操作失败"),
  });
  const toggleHook = useMutation({
    mutationFn: ({ name, enabled }: { name: string; enabled: boolean }) =>
      api.post(`/ai/hooks/${name}`, { enabled, params: null }),
    onSuccess: () => { setMsg("Hook 配置已更新"); void qc.invalidateQueries({ queryKey: ["ai-hooks"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "Hook 配置失败"),
  });
  const claim = useMutation({
    mutationFn: () => api.post<{ task: TaskRow | null }>("/ai/tasks/claim", { agent_id: agentId }),
    onSuccess: (r) => {
      setMsg(r.data.task ? `已认领：${r.data.task.task_key}` : "队列中没有可认领任务");
      void qc.invalidateQueries({ queryKey: ["ai-task-board"] });
    },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "认领失败"),
  });
  const reap = useMutation({
    mutationFn: () => api.post<{ reaped: number }>("/ai/tasks/reap", {}),
    onSuccess: (r) => { setMsg(`租约回收 ${r.data.reaped} 条`); void qc.invalidateQueries({ queryKey: ["ai-task-board"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "回收失败"),
  });
  const retryTask = useMutation({
    mutationFn: (id: string) => api.post(`/ai/tasks/${id}/retry`, {}),
    onSuccess: () => { setMsg("任务已重新入队（尝试次数清零）"); void qc.invalidateQueries({ queryKey: ["ai-task-board"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "重试失败（仅 failed 可重试）"),
  });
  const mineSkill = useMutation({
    mutationFn: () => api.post<{ skill_id: string; merge_advice: { skill_id: string } | null }>("/ai/skills/mine", { run_id: Number(runId) }),
    onSuccess: (r) => setMsg(r.data.merge_advice ? `技能草案 ${r.data.skill_id}：建议合并到 ${r.data.merge_advice.skill_id}` : `技能草案：${r.data.skill_id}（待人工审核）`),
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "技能草案失败"),
  });
  const executePlan = useMutation({
    mutationFn: () => api.post<{ ok: boolean; summary: string; proposals: { plan_id: string }[] }>(`/ai/runs/${Number(runId)}/execute`, {}),
    onSuccess: (r) => setMsg(r.data.ok ? `计划执行完成；写操作提案 ${r.data.proposals.length} 张` : `执行未通过：${r.data.summary}`),
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "计划执行失败"),
  });
  const loadDrafts = useMutation({
    mutationFn: () => api.get<{ drafts: { name: string; storage_key: string }[] }>(`/ai/workspaces/${Number(runId)}`),
    onSuccess: (r) => { setDrafts(r.data.drafts ?? []); setMsg(`工作区草稿 ${(r.data.drafts ?? []).length} 个`); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "工作区加载失败"),
  });
  const promoteDraft = useMutation({
    mutationFn: (d: { name: string; storage_key: string }) => api.post(`/ai/workspaces/${Number(runId)}/promote`, { storage_key: d.storage_key, name: d.name }),
    onSuccess: () => setMsg("草稿已提升到正式命名空间（原草稿保留）"),
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "提升失败"),
  });
  const promoteRecent = useMutation({
    mutationFn: (d: { run_id: string; name: string; storage_key: string }) =>
      api.post(`/ai/workspaces/${Number(d.run_id)}/promote`, { storage_key: d.storage_key, name: d.name }),
    onSuccess: () => { setMsg("草稿已提升到正式命名空间（原草稿保留）"); void qc.invalidateQueries({ queryKey: ["ai-workspace-all"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "提升失败"),
  });
  const enqueue = useMutation({
    mutationFn: () => api.post("/ai/tasks", { task_key: taskKey.trim(), role, skill_id: skillId, priority: 5 }),
    onSuccess: () => { setMsg("任务已入队"); setTaskKey(""); void qc.invalidateQueries({ queryKey: ["ai-task-board"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "入队失败"),
  });

  return (
    <div className="space-y-4">
      {msg && <div className="text-sm text-blue-700 bg-blue-50 rounded px-3 py-2">{msg}</div>}

      <div className="bg-background rounded-lg shadow p-3 space-y-2">
        <div className="text-sm font-medium">技能包（声明式行业包）</div>
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground"><TableRow>
            <TableHead className="text-left px-3 py-2">包</TableHead>
            <TableHead className="text-left px-3 py-2">版本</TableHead>
            <TableHead className="text-left px-3 py-2">状态</TableHead>
            <TableHead className="text-left px-3 py-2">安装</TableHead>
            <TableHead className="text-left px-3 py-2"></TableHead>
          </TableRow></TableHeader>
          <TableBody>
            {(packages.data?.data.packages ?? []).map((p) => (
              <TableRow key={p.package_id} className="border-t">
                <TableCell className="px-3 py-2">{p.name}<div className="font-mono text-[10px] text-gray-400">{p.package_id}</div></TableCell>
                <TableCell className="px-3 py-2">{p.latest_version ?? "-"}</TableCell>
                <TableCell className="px-3 py-2">{p.status}</TableCell>
                <TableCell className="px-3 py-2">{p.installed ? `已装 ${p.installed_version ?? ""}` : "未安装"}</TableCell>
                <TableCell className="px-3 py-2 text-right space-x-2">
                  {p.status === "approved" && !p.installed && (
                    <Button className="text-xs rounded border px-2 py-1" disabled={install.isPending}
                      onClick={() => install.mutate({ id: p.package_id, action: "install" })}>安装</Button>
                  )}
                  {p.installed && <>
                    <Button className="text-xs rounded border px-2 py-1" disabled={install.isPending}
                      onClick={() => install.mutate({ id: p.package_id, action: "rollback" })}>回滚</Button>
                    <Button className="text-xs rounded border px-2 py-1 text-destructive" disabled={install.isPending}
                      onClick={() => install.mutate({ id: p.package_id, action: "uninstall" })}>卸载</Button>
                  </>}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {!packages.isLoading && !(packages.data?.data.packages ?? []).length && (
          <div className="text-xs text-gray-400">暂无已批准技能包（平台审核后出现在此处）</div>
        )}
      </div>

      <div className="bg-background rounded-lg shadow p-3 space-y-2">
        <div className="text-sm font-medium">生命周期 Hook（只能启用平台已注册函数）</div>
        {(hooks.data?.data.hooks ?? []).map((h) => (
          <div key={h.name} className="flex items-center gap-2 text-xs border-t pt-1.5">
            <span className="font-mono">{h.name}</span>
            <span className="text-gray-400">{h.event}</span>
            <span className={h.enabled ? "text-green-700" : "text-gray-400"}>{h.enabled ? "已启用" : "已关闭"}</span>
            <span className="text-gray-400 ml-auto">{h.timeout_ms ?? "-"}ms</span>
            <Button className="rounded border px-2 py-0.5" disabled={!h.registered || toggleHook.isPending}
              onClick={() => toggleHook.mutate({ name: h.name, enabled: !h.enabled })}>
              {h.enabled ? "关闭" : "启用"}
            </Button>
          </div>
        ))}
        {!hooks.isLoading && !(hooks.data?.data.hooks ?? []).length && (
          <div className="text-xs text-gray-400">暂无已注册 Hook</div>
        )}
      </div>

      <div className="bg-background rounded-lg shadow p-3 space-y-2">
        <div className="text-sm font-medium">技能草案 / 草稿工作区（CC17/CC20）</div>
        <div className="flex gap-2 flex-wrap items-center">
          <Input className="border rounded px-2 py-1 text-xs" placeholder="run_id" value={runId}
            onChange={(e) => setRunId(e.target.value)} />
          <Button className="rounded border px-2 py-1 text-xs" disabled={!runId.trim() || mineSkill.isPending}
            onClick={() => mineSkill.mutate()}>存为技能草案</Button>
          <Button className="rounded border px-2 py-1 text-xs" disabled={!runId.trim() || loadDrafts.isPending}
            onClick={() => loadDrafts.mutate()}>查看草稿工作区</Button>
          <Button className="rounded border px-2 py-1 text-xs" disabled={!runId.trim() || executePlan.isPending}
            onClick={() => executePlan.mutate()}>执行已批准计划</Button>
        </div>
        {drafts.map((d) => (
          <div key={d.storage_key} className="flex items-center gap-2 text-xs">
            <span className="font-mono">{d.name}</span>
            <Button className="rounded border px-2 py-0.5 ml-auto" disabled={promoteDraft.isPending}
              onClick={() => promoteDraft.mutate(d)}>提升发布</Button>
          </div>
        ))}
        <div className="text-xs text-gray-400 pt-1">最近草稿（未发布，按 run 隔离）：</div>
        {(recentDrafts.data?.data.drafts ?? []).slice(0, 8).map((d) => (
          <div key={`${d.run_id}-${d.storage_key}`} className="flex items-center gap-2 text-xs">
            <span className="font-mono">{d.name}</span>
            <span className="text-gray-400">run {d.run_id}{d.created_at ? ` · ${d.created_at.slice(0, 10)}` : ""}</span>
            <Button className="rounded border px-2 py-0.5 ml-auto" disabled={promoteRecent.isPending}
              onClick={() => promoteRecent.mutate(d)}>提升发布</Button>
          </div>
        ))}
        {recentDrafts.data?.data.enabled === false && (
          <div className="text-xs text-amber-700">草稿工作区未开启（ff_draft_workspace）</div>
        )}
      </div>

      <div className="bg-background rounded-lg shadow p-3 space-y-2">
        <div className="text-sm font-medium">Agent 任务板（认领 / 租约 / 重投）</div>
        <div className="flex gap-2 flex-wrap items-center">
          <Input className="border rounded px-2 py-1 text-xs" placeholder="agent_id" value={agentId}
            onChange={(e) => setAgentId(e.target.value)} />
          <Button className="rounded border px-2 py-1 text-xs" disabled={claim.isPending}
            onClick={() => claim.mutate()}>认领一张</Button>
          <Button className="rounded border px-2 py-1 text-xs" disabled={reap.isPending}
            onClick={() => reap.mutate()}>回收过期租约</Button>
          <span className="text-xs text-gray-400">新任务：</span>
          <Input className="border rounded px-2 py-1 text-xs" placeholder="task_key" value={taskKey}
            onChange={(e) => setTaskKey(e.target.value)} />
          <Input className="border rounded px-2 py-1 text-xs w-24" placeholder="role" value={role}
            onChange={(e) => setRole(e.target.value)} />
          <Input className="border rounded px-2 py-1 text-xs" placeholder="skill_id" value={skillId}
            onChange={(e) => setSkillId(e.target.value)} />
          <Button className="rounded bg-primary px-2 py-1 text-xs text-white disabled:opacity-50"
            disabled={!taskKey.trim() || enqueue.isPending} onClick={() => enqueue.mutate()}>入队</Button>
        </div>
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground"><TableRow>
            <TableHead className="text-left px-3 py-2">任务</TableHead>
            <TableHead className="text-left px-3 py-2">角色/技能</TableHead>
            <TableHead className="text-left px-3 py-2">状态</TableHead>
            <TableHead className="text-left px-3 py-2">尝试</TableHead>
            <TableHead className="text-left px-3 py-2">租约</TableHead>
            <TableHead className="text-left px-3 py-2"></TableHead>
          </TableRow></TableHeader>
          <TableBody>
            {(tasks.data?.data.tasks ?? []).map((t) => (
              <TableRow key={t.task_id} className="border-t">
                <TableCell className="px-3 py-2 font-mono text-xs">{t.task_key}</TableCell>
                <TableCell className="px-3 py-2 text-xs">{t.role} · {t.skill_id}</TableCell>
                <TableCell className="px-3 py-2 text-xs">{t.status}</TableCell>
                <TableCell className="px-3 py-2 text-xs">{t.attempts}</TableCell>
                <TableCell className="px-3 py-2 text-xs">{t.lease_owner ?? "-"}{t.error ? ` · ${t.error}` : ""}</TableCell>
                <TableCell className="px-3 py-2 text-right">
                  {t.status === "failed" && (
                    <Button className="text-xs rounded border px-2 py-0.5" disabled={retryTask.isPending}
                      onClick={() => retryTask.mutate(t.task_id)}>重试</Button>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {tasks.data?.data.enabled === false && (
          <div className="text-xs text-amber-700">任务板未开启（ff_agent_task_board）</div>
        )}
      </div>
    </div>
  );
}
