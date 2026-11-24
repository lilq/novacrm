/** 记忆管理（I7 记忆 W2）：与自己相关的记忆的查看与人工治理，以及「AI 对我的了解」。
 *
 * 个人记忆（我的回复风格偏好）**只有本人可见**——由数据库层的限制性策略强制，不是界面过滤；
 * 待确认的记忆需你确认后才生效；失效与删除都保留墓碑元数据供审计。 */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { Badge, BTN, CARD, INPUT, Notice, PageHead, errMsg, useMsg } from "./i7ui";
import { MEM_KEY_LABELS, MemoryTable, type MemKey, type MemRow } from "./MemoryPanel";

export default function Memory() {
  const qc = useQueryClient();
  const m = useMsg();
  const [status, setStatus] = useState<number | "">("");
  const [keyFilter, setKeyFilter] = useState("");
  const [value, setValue] = useState("");

  const keys = useQuery({ queryKey: ["memory-keys"], queryFn: () => api.get<MemKey[]>("/ai/memory/keys"), retry: false });
  const list = useQuery({
    queryKey: ["memory-all", status, keyFilter],
    queryFn: () => api.get<MemRow[]>(`/ai/memory?${status === "" ? "" : `status=${status}&`}${keyFilter ? `mem_key=${keyFilter}` : ""}`),
    retry: false,
  });
  const refresh = () => { void qc.invalidateQueries({ queryKey: ["memory-all"] }); void qc.invalidateQueries({ queryKey: ["memory-list"] }); };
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
  return (
    <div className="space-y-4">
      <PageHead page="记忆" title="我的记忆" desc="记忆是历史记录的参考信息，与业务数据冲突时以业务数据为准；不参与任何授权判断。锚定到具体客户/项目的记忆在对应详情页的「AI 记住的」面板里管理。" />
      <Notice msg={m.msg} />
      <div className={`${CARD} p-4 text-sm space-y-3`}>
        <div className="font-medium">AI 对我的了解 <span className="text-xs text-gray-400 font-normal">仅本人可见（数据库层强制）</span></div>
        <div className="text-xs text-gray-500">告诉 AI 你希望它怎么回复你，例如「回复请简洁分点」「先给结论再给依据」。随时可以修改或删除。</div>
        <div className="flex flex-wrap gap-2">
          <input className={`${INPUT} flex-1 min-w-64`} placeholder="我的回复风格偏好（一句话）" maxLength={500} value={value} onChange={(e) => setValue(e.target.value)} />
          <button className={BTN} disabled={value.trim().length < 2 || add.isPending} onClick={() => add.mutate()}>记下</button>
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

      <div className="flex flex-wrap gap-2 items-center text-sm">
        <select className={INPUT} value={status} onChange={(e) => setStatus(e.target.value === "" ? "" : Number(e.target.value))}>
          <option value="">全部状态{pending ? `（待确认 ${pending}）` : ""}</option>
          <option value={0}>待确认</option><option value={1}>生效</option><option value={2}>已被取代</option>
          <option value={3}>已失效</option><option value={4}>已清除</option><option value={5}>已过期</option>
        </select>
        <select className={INPUT} value={keyFilter} onChange={(e) => setKeyFilter(e.target.value)}>
          <option value="">全部类型</option>
          {(keys.data?.data ?? []).map((k) => <option key={k.mem_key} value={k.mem_key}>{MEM_KEY_LABELS[k.mem_key] ?? k.mem_key}</option>)}
        </select>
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
