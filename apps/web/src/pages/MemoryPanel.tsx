/** 对象详情页的「AI 记住的」面板（I7 记忆 W2）：查看锚定到该对象的记忆、手动添加、确认/置顶/失效/删除。
 *
 * 记忆只是历史参考：与业务数据冲突时以业务数据为准，不参与任何授权判断。能写哪些内容由键注册表决定
 * （服务端校验：键白名单、联系方式/敏感信息不入记忆、注入特征强制待审）；销售代表只能管理与自己相关的记忆。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow, Textarea } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { Badge, BTN, BTN_PLAIN, INPUT, Notice, Panel, TD, TH, errMsg, useMsg } from "./i7ui";

export interface MemRow {
  id: string; mem_key: string; scope_type: number; anchors: { type: string; id: string }[]; value_text: string;
  trust_level: number; trust_label: string; confidence: string | null; status: number; status_label: string; pinned: boolean;
  source_taint: number; author_agent_id: string; evidence: { quotes: string[]; run_id: string | null; trust: number }[];
  recorded_at: string; use_count: number;
}
export interface MemKey { mem_key: string; scope: string; ttl_days: number; max_cardinality: number; review: string; data_class: number; trust_to_activate: number; enabled?: boolean; tripped?: boolean }

export const MEM_KEY_LABELS: Record<string, string> = {
  "customer.preference": "业主偏好", "customer.decision_note": "决策链叙述", "project.commitment": "双方承诺事项",
  "contact.comm_pref": "联系人沟通偏好", "user.reply_style": "我的回复风格偏好",
};
const TRUST_TONE: Record<number, "gray" | "amber" | "blue" | "green"> = { 0: "gray", 1: "amber", 2: "blue", 3: "blue", 4: "green" };
const STATUS_TONE: Record<number, "gray" | "amber" | "green" | "gray"> = { 0: "amber", 1: "green", 2: "gray", 3: "gray", 4: "gray", 5: "gray" };

/** 记忆表格 + 人工治理操作（对象详情面板与「我的记忆」页共用）。 */
export function MemoryTable({ rows, onChanged, empty = "还没有相关的记忆" }: { rows: MemRow[]; onChanged: () => void; empty?: string }) {
  const m = useMsg();
  const act = useMutation({
    mutationFn: (vars: { id: string; op: "confirm" | "pin" | "invalidate" | "forget"; body?: unknown }) => {
      if (vars.op === "forget") return api.del<MemRow>(`/ai/memory/${vars.id}`);
      return api.post<MemRow>(`/ai/memory/${vars.id}/${vars.op}`, vars.body ?? {});
    },
    onSuccess: (d, vars) => {
      m.ok(vars.op === "confirm" ? "已确认：该记忆按「人工确认」生效" : vars.op === "pin" ? (d.data.pinned ? "已置顶（AI 不可自动失效或覆盖）" : "已取消置顶")
        : vars.op === "invalidate" ? "已标记失效：正文保留为历史，不再用于参考" : "已删除：正文与向量清除，保留墓碑元数据供审计");
      onChanged();
    },
    onError: (e) => m.err(e, "操作失败"),
  });
  return (
    <>
      <Notice msg={m.msg} />
            <Table className="w-full text-sm">
              <TableHeader className="bg-secondary text-muted-foreground"><TableRow><TableHead className={TH}>内容</TableHead><TableHead className={TH}>信任</TableHead><TableHead className={TH}>状态</TableHead><TableHead className={TH}>来源</TableHead><TableHead className={TH}>记录时间</TableHead><TableHead className={TH}>操作</TableHead></TableRow></TableHeader>
              <TableBody>
                {rows.map((r) => (
                  <TableRow key={r.id} className="border-t align-top">
                    <TableCell className={`${TD} max-w-md`}>
                      <span className="font-medium">{r.value_text || "（正文已清除）"}</span>
                      <div className="text-xs text-gray-400 mt-0.5">{MEM_KEY_LABELS[r.mem_key] ?? r.mem_key}{r.pinned ? " · 已置顶" : ""}</div>
                      {r.evidence?.[0]?.quotes?.[0] && <div className="text-xs text-muted-foreground mt-1">依据：「{r.evidence[0].quotes[0]}」</div>}
                    </TableCell>
                    <TableCell className={TD}><Badge tone={TRUST_TONE[r.trust_level] ?? "gray"}>{r.trust_label}</Badge></TableCell>
                    <TableCell className={TD}><Badge tone={STATUS_TONE[r.status] ?? "gray"}>{r.status_label}</Badge></TableCell>
                    <TableCell className={`${TD} text-muted-foreground`}>{r.author_agent_id === "member" ? "成员添加" : "AI 抽取"}</TableCell>
                    <TableCell className={`${TD} text-muted-foreground`}>{fmtTime(r.recorded_at)}</TableCell>
                    <TableCell className={TD}>
                      {(r.status === 0 || r.status === 1) && (
                        <div className="flex flex-wrap gap-1">
                          {r.status === 0 && <Button className={BTN_PLAIN} disabled={act.isPending} onClick={() => act.mutate({ id: r.id, op: "confirm" })}>确认</Button>}
                          <Button className={BTN_PLAIN} disabled={act.isPending} onClick={() => act.mutate({ id: r.id, op: "pin", body: { pinned: !r.pinned } })}>{r.pinned ? "取消置顶" : "置顶"}</Button>
                          {r.status === 1 && <Button className={BTN_PLAIN} disabled={act.isPending}
                            onClick={() => act.mutate({ id: r.id, op: "invalidate", body: { reason: window.prompt("这条记忆为什么已不成立？（可选）") || null } })}>标记失效</Button>}
                          <Button className="border border-destructive/40 text-destructive rounded px-3 py-1.5 text-xs hover:bg-red-50 disabled:opacity-50"
                            onClick={() => { if (window.confirm("删除这条记忆？正文与向量将被清除，仅保留墓碑元数据供审计。")) act.mutate({ id: r.id, op: "forget" }); }}>删除</Button>
                        </div>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
      {!rows.length && <div className="p-6 text-sm text-gray-400 text-center">{empty}</div>}
    </>
  );
}

export function MemoryPanel({ anchorType, anchorId }: { anchorType: "customer" | "project" | "contact"; anchorId: string }) {
  const qc = useQueryClient();
  const m = useMsg();
  const [value, setValue] = useState("");
  const [key, setKey] = useState("");
  const [text, setText] = useState("");
  const [extracting, setExtracting] = useState(false);

  const keys = useQuery({ queryKey: ["memory-keys"], queryFn: () => api.get<MemKey[]>("/ai/memory/keys"), retry: false });
  const list = useQuery({
    queryKey: ["memory-list", anchorType, anchorId],
    queryFn: () => api.get<MemRow[]>(`/ai/memory?anchor_type=${anchorType}&anchor_id=${anchorId}`),
    retry: false,
    refetchInterval: extracting ? 5000 : false,
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["memory-list"] });

  const add = useMutation({
    mutationFn: () => api.post<MemRow>("/ai/memory", { mem_key: key, value_text: value, anchors: [{ type: anchorType, id: anchorId }] }),
    onSuccess: (d) => {
      m.ok(d.data.status === 1 ? "已记下（作为你的陈述直接生效）" : "已记下，等待确认后生效");
      setValue("");
      refresh();
    },
    onError: (e) => m.err(e, "未能添加"),
  });
  const extract = useMutation({
    mutationFn: () => api.post<{ run_id: string; queued: boolean }>("/ai/memory/extract", { text, anchors: [{ type: anchorType, id: anchorId }] }),
    onSuccess: () => { m.ok("已提交抽取：后台从这段沟通记录里找出值得记住的偏好与承诺，完成后出现在下方列表"); setText(""); setExtracting(true); setTimeout(() => setExtracting(false), 90_000); },
    onError: (e) => m.err(e, "抽取失败"),
  });

  const disabled = keys.isError;
  const usable = (keys.data?.data ?? []).filter((k) => k.scope === anchorType);
  const rows = list.data?.data ?? [];
  return (
    <Panel title={`AI 记住的（锚定到此${anchorType === "customer" ? "客户" : anchorType === "project" ? "项目" : "联系人"}）`}>
      {disabled ? (
          <div className="p-4 text-sm text-muted-foreground">{errMsg(keys.error, "记忆功能不可用")}</div>
        ) : (
          <div className="p-4 space-y-3 text-sm">
            <Notice msg={m.msg} />
            <div className="text-xs text-muted-foreground">记忆是历史记录的参考信息，与业务数据冲突时以业务数据为准；不参与任何授权判断。手机号、证件号等联系方式与敏感个人信息不会入记忆。</div>
            <div className="flex flex-wrap gap-2 items-end">
              <NativeSelect className={INPUT} value={key} onChange={(e) => setKey(e.target.value)}>
                <option value="">记一条…</option>
                {usable.map((k) => <option key={k.mem_key} value={k.mem_key}>{MEM_KEY_LABELS[k.mem_key] ?? k.mem_key}</option>)}
              </NativeSelect>
              <Input className={`${INPUT} flex-1 min-w-56`} placeholder="一句话（≤500 字），如：偏好装配式钢结构方案" maxLength={500} value={value} onChange={(e) => setValue(e.target.value)} />
              <Button className={BTN} disabled={!key || value.trim().length < 2 || add.isPending} onClick={() => add.mutate()}>添加</Button>
            </div>
            <details className="text-xs text-muted-foreground">
              <summary className="cursor-pointer">从一段沟通记录里自动找出值得记住的内容</summary>
              <div className="mt-2 flex flex-col gap-2">
                <Textarea className={`${INPUT} w-full`} rows={3} minLength={10} maxLength={4000} placeholder="粘贴拜访/沟通记录（10–4000 字）——由 AI 找出偏好、承诺事项等；只有通过逐字证据校验的内容才会记下"
                  value={text} onChange={(e) => setText(e.target.value)} />
                <div><Button className={BTN_PLAIN} disabled={text.trim().length < 10 || extract.isPending} onClick={() => extract.mutate()}>{extract.isPending ? "提交中…" : extracting ? "抽取中…" : "开始抽取"}</Button></div>
              </div>
            </details>
            {list.isError && <Notice msg={{ kind: "err", text: errMsg(list.error, "记忆加载失败") }} />}
            <MemoryTable rows={rows} onChanged={refresh} empty="还没有与该对象相关的记忆" />
          </div>
        )}
    </Panel>
  );
}
