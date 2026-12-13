/** 记忆管理（I7 记忆 W2）：与自己相关的记忆的查看与人工治理，以及「AI 对我的了解」。
 *
 * 个人记忆（我的回复风格偏好）**只有本人可见**——由数据库层的限制性策略强制，不是界面过滤；
 * 待确认的记忆需你确认后才生效；失效与删除都保留墓碑元数据供审计。 */
import { Button, Input, NativeSelect } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { Badge, BTN, BTN_PLAIN, CARD, INPUT, Notice, PageHead, errMsg, useMsg } from "./i7ui";
import { MEM_KEY_LABELS, MemoryTable, type MemKey, type MemRow } from "./MemoryPanel";
import { RelationEdge, RelationTimeline } from "./aiui";

/** V3-P1-2：记忆关系时间线（按锚点查 1 跳；可重抽关系）。 */
function MemoryGraphCard() {
  const m = useMsg();
  const [atype, setAtype] = useState("customer");
  const [aid, setAid] = useState("");
  const graph = useQuery({
    queryKey: ["memory-graph", atype, aid],
    queryFn: () => api.get<{ items: RelationEdge[] }>(`/ai/memory/graph?anchor_type=${atype}&anchor_id=${encodeURIComponent(aid)}`),
    enabled: aid.trim().length > 0,
    retry: false,
  });
  const extract = useMutation({
    mutationFn: () => api.post<{ memories: number; edges_created: number }>("/ai/memory/graph/extract", {
      anchor: { type: atype, id: aid.trim() },
    }),
    onSuccess: (d) => { m.ok(`已从 ${d.data.memories} 条记忆抽取关系（新增 ${d.data.edges_created} 条）`); void graph.refetch(); },
    onError: (e) => m.err(e, "抽取失败"),
  });
  return (
    <div className={`${CARD} p-4 text-sm space-y-2`}>
      <div className="font-medium">记忆关系 <span className="text-xs text-gray-400 font-normal">客户/项目/联系人 1 跳关系与有效期</span></div>
      <div className="flex flex-wrap gap-2">
        <NativeSelect className={`${INPUT} w-28`} value={atype} onChange={(e) => setAtype(e.target.value)}>
          <option value="customer">客户</option><option value="project">项目</option><option value="contact">联系人</option>
        </NativeSelect>
        <Input className={`${INPUT} flex-1 min-w-48`} placeholder="对象 ID" value={aid} onChange={(e) => setAid(e.target.value)} />
        <Button className={BTN} disabled={!aid.trim() || extract.isPending} onClick={() => extract.mutate()}>从记忆抽取</Button>
      </div>
      <Notice msg={m.msg} />
      {graph.isError && <div className="text-xs text-destructive">{errMsg(graph.error, "关系加载失败")}</div>}
      {aid.trim() ? <RelationTimeline edges={graph.data?.data?.items} /> : <div className="text-xs text-gray-400">输入对象 ID 查看关系</div>}
    </div>
  );
}

/** 租户管理员：记忆键策略 + 熔断 + 质量指标（P1-3/P2-3；非管理员 quality 查询 403 时整卡不渲染）。 */
function MemoryPolicyCard({ keys, metrics, onChanged }: {
  keys: MemKey[];
  metrics: { active?: number; proposed?: number; correction_rate?: number; citation_rate?: number; stale_rate?: number };
  onChanged: () => void;
}) {
  const m = useMsg();
  const save = useMutation({
    mutationFn: ({ key, enabled, ttl }: { key: string; enabled: boolean; ttl: number }) =>
      api.put(`/ai/memory/keys/${key}`, { enabled, ttl_days_override: ttl }),
    onSuccess: () => { m.ok("记忆键策略已保存（只能收窄）"); onChanged(); },
    onError: (e) => m.err(e, "保存失败"),
  });
  const trip = useMutation({
    mutationFn: ({ key, tripped }: { key: string; tripped: boolean }) =>
      api.post(`/ai/memory/keys/${key}/state`, { tripped, reason: tripped ? "管理员熔断" : null }),
    onSuccess: () => { m.ok("熔断状态已更新"); onChanged(); },
    onError: (e) => m.err(e, "操作失败"),
  });
  return (
    <div className={`${CARD} p-4 text-sm space-y-3`}>
      <div className="font-medium">记忆质量（近 7 日）</div>
      <div className="grid grid-cols-2 md:grid-cols-5 gap-2 text-xs">
        <div>生效 <b>{metrics.active ?? 0}</b></div>
        <div>待审 <b>{metrics.proposed ?? 0}</b></div>
        <div>修正率 <b>{Math.round((metrics.correction_rate ?? 0) * 100)}%</b></div>
        <div>引用率 <b>{Math.round((metrics.citation_rate ?? 0) * 100)}%</b></div>
        <div>陈旧率 <b>{Math.round((metrics.stale_rate ?? 0) * 100)}%</b></div>
      </div>
      <div className="font-medium pt-1">键策略 <span className="text-xs text-gray-400 font-normal">禁用或缩短 TTL；不能新增键或延长上限</span></div>
      <div className="space-y-2">
        {keys.map((k) => (
          <div key={k.mem_key} className="flex flex-wrap items-center gap-2">
            <span className="min-w-40">{MEM_KEY_LABELS[k.mem_key] ?? k.mem_key}</span>
            <label className="flex items-center gap-1 text-xs">
              <Input type="checkbox" checked={k.enabled !== false}
                     onChange={(e) => save.mutate({ key: k.mem_key, enabled: e.target.checked, ttl: k.ttl_days })} />
              启用
            </label>
            <Input type="number" min={1} max={3650} defaultValue={k.ttl_days} className={`${INPUT} w-24`}
                   onBlur={(e) => save.mutate({ key: k.mem_key, enabled: k.enabled !== false, ttl: Number(e.target.value) })} />
            <span className="text-xs text-gray-400">天</span>
            <Button className={`${BTN} ml-auto`} onClick={() => trip.mutate({ key: k.mem_key, tripped: !k.tripped })}>
              {k.tripped ? "恢复" : "熔断"}
            </Button>
          </div>
        ))}
      </div>
      <Notice msg={m.msg} />
    </div>
  );
}

export default function Memory() {
  const qc = useQueryClient();
  const m = useMsg();
  const [status, setStatus] = useState<number | "">("");
  const [keyFilter, setKeyFilter] = useState("");
  const [value, setValue] = useState("");

  const keys = useQuery({ queryKey: ["memory-keys"], queryFn: () => api.get<MemKey[]>("/ai/memory/keys"), retry: false });
  const quality = useQuery({
    queryKey: ["memory-metrics"],
    queryFn: () => api.get<Record<string, number>[]>("/ai/memory/metrics?days=7"),
    retry: false,  // 非管理员 403：整张管理员卡不渲染
  });
  const list = useQuery({
    queryKey: ["memory-all", status, keyFilter],
    queryFn: () => api.get<MemRow[]>(`/ai/memory?${status === "" ? "" : `status=${status}&`}${keyFilter ? `mem_key=${keyFilter}` : ""}`),
    retry: false,
  });
  const refresh = () => { void qc.invalidateQueries({ queryKey: ["memory-all"] }); void qc.invalidateQueries({ queryKey: ["memory-list"] }); void qc.invalidateQueries({ queryKey: ["memory-keys"] }); void qc.invalidateQueries({ queryKey: ["memory-metrics"] }); };
  const add = useMutation({
    mutationFn: () => api.post<MemRow>("/ai/memory", { mem_key: "user.reply_style", value_text: value, anchors: [] }),
    onSuccess: (d) => { m.ok(d.data.status === 1 ? "已记下你的回复风格偏好" : "已记下，等待确认后生效"); setValue(""); refresh(); },
    onError: (e) => m.err(e, "未能添加"),
  });

  if (keys.isError) {
    return (
      <div className="space-y-4 max-w-3xl">
        <PageHead page="记忆" title="我的记忆" />
        <Notice msg={{ kind: "err", text: errMsg(keys.error, "记忆功能不可用") }} />
      </div>
    );
  }
  const rows = list.data?.data ?? [];
  const mine = rows.filter((r) => r.scope_type === 4 && (r.status === 0 || r.status === 1));
  const pending = rows.filter((r) => r.status === 0).length;
  const confirmAll = async () => {
    const targets = rows.filter((r) => r.status === 0);
    if (!targets.length) return;
    if (!window.confirm(`确认 ${targets.length} 条自动抽取的待审记忆？确认后作为参考事实生效。`)) return;
    let ok = 0;
    for (const r of targets) {
      try { await api.post(`/ai/memory/${r.id}/confirm`, {}); ok += 1; } catch { /* 单条失败不阻断批量 */ }
    }
    m.ok(`已确认 ${ok}/${targets.length} 条`);
    refresh();
  };
  return (
    <div className="space-y-4">
      <PageHead page="记忆" title="我的记忆" desc="记忆是历史记录的参考信息，与业务数据冲突时以业务数据为准；不参与任何授权判断。锚定到具体客户/项目的记忆在对应详情页的「AI 记住的」面板里管理。" />
      <Notice msg={m.msg} />
      <MemoryGraphCard />
      <div className={`${CARD} p-4 text-sm space-y-3`}>
        <div className="font-medium">AI 对我的了解 <span className="text-xs text-gray-400 font-normal">仅本人可见（数据库层强制）</span></div>
        <div className="text-xs text-muted-foreground">告诉 AI 你希望它怎么回复你，例如「回复请简洁分点」「先给结论再给依据」。随时可以修改或删除。</div>
        <div className="flex flex-wrap gap-2">
          <Input className={`${INPUT} flex-1 min-w-64`} placeholder="我的回复风格偏好（一句话）" maxLength={500} value={value} onChange={(e) => setValue(e.target.value)} />
          <Button className={BTN} disabled={value.trim().length < 2 || add.isPending} onClick={() => add.mutate()}>记下</Button>
        </div>
        {mine.length ? (
          <ul className="space-y-1">
            {mine.map((r) => (
              <li key={r.id} className="flex items-center gap-2">
                <span>{r.value_text}</span><Badge tone={r.status === 1 ? "green" : "amber"}>{r.status_label}</Badge>
              </li>
            ))}
          </ul>
        ) : <div className="text-xs text-gray-400">还没有记录</div>}
      </div>

      {quality.isSuccess && (
        <MemoryPolicyCard keys={keys.data?.data ?? []} metrics={(quality.data?.data ?? [])[0] ?? {}} onChanged={refresh} />
      )}

      <div className="flex flex-wrap gap-2 items-center text-sm">
        <NativeSelect className={INPUT} value={status} onChange={(e) => setStatus(e.target.value === "" ? "" : Number(e.target.value))}>
          <option value="">全部状态{pending ? `（待确认 ${pending}）` : ""}</option>
          <option value={0}>待确认</option><option value={1}>生效</option><option value={2}>已被取代</option>
          <option value={3}>已失效</option><option value={4}>已清除</option><option value={5}>已过期</option>
        </NativeSelect>
        <NativeSelect className={INPUT} value={keyFilter} onChange={(e) => setKeyFilter(e.target.value)}>
          <option value="">全部类型</option>
          {(keys.data?.data ?? []).map((k) => <option key={k.mem_key} value={k.mem_key}>{MEM_KEY_LABELS[k.mem_key] ?? k.mem_key}</option>)}
        </NativeSelect>
        {pending > 0 && (
          <Button className={BTN_PLAIN} onClick={() => void confirmAll()}>批量确认待审（{pending}）</Button>
        )}
      </div>
      {list.isError && <Notice msg={{ kind: "err", text: errMsg(list.error, "记忆加载失败") }} />}
      <div className={`${CARD} overflow-hidden`}>
        <MemoryTable rows={rows} onChanged={refresh} empty="没有符合条件的记忆" />
      </div>
      <div className="text-xs text-gray-400">
        每类记忆的保留期由键注册表规定（到期后再保留 30 天墓碑）；手机号、证件号等联系方式与敏感个人信息不会入记忆；
        AI 抽取的内容若带有指令式语句，只会进入「待确认」且不会自动生效。
      </div>
    </div>
  );
}
