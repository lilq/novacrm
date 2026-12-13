/** CC12/CC13/CC16 生态与运维（移动端只读 + 简单动作）：技能包、Hook、任务板。 */
import React, { useCallback, useState } from "react";
import { Text, TextInput, TouchableOpacity, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { ApiError, apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface PackageRow { package_id: string; name: string; status: string; installed: boolean; installed_version: string | null }
interface HookRow { name: string; event: string; enabled: boolean }
interface TaskRow { task_id: string; task_key: string; role: string; status: string; attempts: number }

export function AiEcosystemPanel() {
  const [packages, setPackages] = useState<PackageRow[]>([]);
  const [hooks, setHooks] = useState<HookRow[]>([]);
  const [tasks, setTasks] = useState<TaskRow[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [runId, setRunId] = useState("");
  const [drafts, setDrafts] = useState<{ name: string; storage_key: string }[]>([]);
  const [recent, setRecent] = useState<{ run_id: string; name: string; created_at?: string }[]>([]);

  const load = useCallback(async () => {
    try {
      setPackages((await apiGet<{ packages: PackageRow[] }>("/ai/packages")).packages ?? []);
      setHooks((await apiGet<{ hooks: HookRow[] }>("/ai/hooks")).hooks ?? []);
      setTasks((await apiGet<{ tasks: TaskRow[] }>("/ai/tasks?limit=10")).tasks ?? []);
      setRecent((await apiGet<{ drafts: { run_id: string; name: string; created_at?: string }[] }>("/ai/workspaces")).drafts ?? []);
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "加载生态面板失败");
    }
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  const packageAction = async (id: string, action: "install" | "uninstall" | "rollback") => {
    try {
      await apiPost(`/ai/packages/${id}/${action}`, {});
      setMsg(action === "install" ? `已安装 ${id}` : action === "rollback" ? `已回滚 ${id}` : `已卸载 ${id}`);
      await load();
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "技能包操作失败"); }
  };
  const retryTask = async (id: string) => {
    try {
      await apiPost(`/ai/tasks/${id}/retry`, {});
      setMsg("任务已重新入队（尝试次数清零）");
      await load();
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "重试失败（仅 failed 可重试）"); }
  };
  const mineSkill = async () => {
    try {
      const r = await apiPost<{ skill_id: string }>("/ai/skills/mine", { run_id: Number(runId) });
      setMsg(`技能草案：${r.skill_id}（待人工审核）`);
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "技能草案失败"); }
  };
  const executePlan = async () => {
    try {
      const r = await apiPost<{ ok: boolean; proposals: unknown[] }>(`/ai/runs/${Number(runId)}/execute`, {});
      setMsg(r.ok ? `计划执行完成（写提案 ${r.proposals.length} 张）` : "计划执行未通过，需人工复核");
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "计划执行失败"); }
  };
  const loadWorkspace = async () => {
    try {
      const r = await apiGet<{ drafts: { name: string; storage_key: string }[] }>(`/ai/workspaces/${Number(runId)}`);
      setDrafts(r.drafts ?? []);
      setMsg(`工作区草稿 ${(r.drafts ?? []).length} 个`);
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "工作区加载失败"); }
  };
  const claim = async () => {
    try {
      await apiPost("/ai/tasks/claim", { agent_id: "a1_lead" });
      setMsg("已发起认领（无任务时为空操作）");
      await load();
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "认领失败"); }
  };

  return (
    <View style={{ marginTop: 12 }}>
      {msg ? <Text style={{ fontSize: 11, color: colors.mutedForeground, marginBottom: 4 }}>{msg}</Text> : null}
      <Text style={{ fontSize: 12, fontWeight: "600", color: colors.foreground }}>技能包</Text>
      {packages.slice(0, 5).map((p) => (
        <View key={p.package_id} style={{ flexDirection: "row", alignItems: "center", marginTop: 4 }}>
          <Text style={{ fontSize: 11, color: colors.foreground, flexShrink: 1 }}>{p.name}</Text>
          <Text style={{ fontSize: 10, color: extraColors.subtle, marginLeft: 6 }}>{p.status}</Text>
          {p.status === "approved" && !p.installed ? (
            <TouchableOpacity onPress={() => void packageAction(p.package_id, "install")} style={{ marginLeft: "auto" }}>
              <Text style={{ fontSize: 11, color: "#4f46e5" }}>安装</Text>
            </TouchableOpacity>
          ) : null}
          {p.installed ? (
            <>
              <TouchableOpacity onPress={() => void packageAction(p.package_id, "rollback")} style={{ marginLeft: 8 }}>
                <Text style={{ fontSize: 11, color: "#4f46e5" }}>回滚</Text>
              </TouchableOpacity>
              <TouchableOpacity onPress={() => void packageAction(p.package_id, "uninstall")} style={{ marginLeft: 8 }}>
                <Text style={{ fontSize: 11, color: colors.destructive }}>卸载</Text>
              </TouchableOpacity>
            </>
          ) : null}
        </View>
      ))}
      {!packages.length ? <Text style={{ fontSize: 11, color: extraColors.subtle }}>暂无已批准技能包</Text> : null}

      <Text style={{ fontSize: 12, fontWeight: "600", color: colors.foreground, marginTop: 10 }}>技能草案 / 草稿工作区</Text>
      <View style={{ flexDirection: "row", alignItems: "center", marginTop: 4 }}>
        <TextInput style={{ flex: 1, borderWidth: 1, borderColor: colors.secondary, borderRadius: 4, paddingHorizontal: 8, paddingVertical: 3, fontSize: 11, color: colors.foreground }}
          placeholder="run_id" placeholderTextColor={extraColors.subtle} value={runId} onChangeText={setRunId} />
        <TouchableOpacity onPress={() => void mineSkill()} style={{ marginLeft: 8 }}>
          <Text style={{ fontSize: 11, color: "#4f46e5" }}>存为技能</Text>
        </TouchableOpacity>
        <TouchableOpacity onPress={() => void loadWorkspace()} style={{ marginLeft: 8 }}>
          <Text style={{ fontSize: 11, color: "#4f46e5" }}>草稿区</Text>
        </TouchableOpacity>
        <TouchableOpacity onPress={() => void executePlan()} style={{ marginLeft: 8 }}>
          <Text style={{ fontSize: 11, color: "#4f46e5" }}>执行计划</Text>
        </TouchableOpacity>
      </View>
      {drafts.map((d) => (
        <Text key={d.storage_key} style={{ fontSize: 11, color: colors.mutedForeground, marginTop: 3 }}>{d.name}</Text>
      ))}
      {recent.length ? (
        <Text style={{ fontSize: 12, fontWeight: "600", color: colors.foreground, marginTop: 10 }}>最近草稿（未发布）</Text>
      ) : null}
      {recent.slice(0, 6).map((d) => (
        <Text key={`${d.run_id}-${d.name}`} style={{ fontSize: 11, color: colors.mutedForeground, marginTop: 3 }}>
          {d.name} · run {d.run_id}{d.created_at ? ` · ${d.created_at.slice(0, 10)}` : ""}
        </Text>
      ))}

      <Text style={{ fontSize: 12, fontWeight: "600", color: colors.foreground, marginTop: 10 }}>生命周期 Hook</Text>
      {hooks.slice(0, 6).map((h) => (
        <Text key={h.name} style={{ fontSize: 11, color: colors.mutedForeground, marginTop: 3 }}>
          {h.name} · {h.event} · {h.enabled ? "已启用" : "已关闭"}
        </Text>
      ))}

      <View style={{ flexDirection: "row", alignItems: "center", marginTop: 10 }}>
        <Text style={{ fontSize: 12, fontWeight: "600", color: colors.foreground }}>Agent 任务板</Text>
        <TouchableOpacity onPress={() => void claim()} style={{ marginLeft: "auto" }}>
          <Text style={{ fontSize: 11, color: "#4f46e5" }}>认领一张</Text>
        </TouchableOpacity>
      </View>
      {tasks.slice(0, 6).map((t) => (
        <View key={t.task_id} style={{ flexDirection: "row", alignItems: "center", marginTop: 3 }}>
          <Text style={{ fontSize: 11, color: colors.mutedForeground, flex: 1 }}>
            {t.task_key} · {t.role} · {t.status} · 尝试 {t.attempts}
          </Text>
          {t.status === "failed" ? (
            <TouchableOpacity onPress={() => void retryTask(t.task_id)}>
              <Text style={{ fontSize: 11, color: "#4f46e5" }}>重试</Text>
            </TouchableOpacity>
          ) : null}
        </View>
      ))}
      {!tasks.length ? <Text style={{ fontSize: 11, color: extraColors.subtle }}>队列为空</Text> : null}
    </View>
  );
}
