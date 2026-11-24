/** P25 考核表（I7）：按周期为成员建考核表（指标项 + 权重），被考核人自评、经理评分（加权总分由服务端算），归档。 */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { useMe, isTenantAdmin } from "@/hooks/useMe";
import { Badge, BTN, BTN_PLAIN, CARD, INPUT, Notice, PageHead, PeriodPicker, TD, TH, WideModal, useMsg } from "./i7ui";

interface Item { id: string; name: string; weight: string; self_score: string | null; manager_score: string | null; note: string | null }
interface Assessment {
  id: string; period: string; user_id: string; user_name: string; manager_name: string | null;
  self_total: string | null; manager_total: string | null; status: number; status_label: string; comment: string | null;
  can_self: boolean; can_score: boolean; can_archive: boolean; time: string; items?: Item[];
}
interface Member { membership_id: string; user_id: string; realname: string }

export default function Assessments() {
  const me = useMe();
  const qc = useQueryClient();
  const m = useMsg();
  const [period, setPeriod] = useState(`${new Date().getFullYear()}-${String(new Date().getMonth() + 1).padStart(2, "0")}`);
  const [open, setOpen] = useState<Assessment | null>(null);
  const [scores, setScores] = useState<Record<string, string>>({});
  const [comment, setComment] = useState("");
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ user_id: "", items: [{ name: "", weight: "" }] });

  const list = useQuery({ queryKey: ["assessments", period], queryFn: () => api.get<Assessment[]>(`/assessments?period=${period}`) });
  const detail = useQuery({ queryKey: ["assessment", open?.id], queryFn: () => api.get<Assessment>(`/assessments/${open!.id}`), enabled: !!open });
  const members = useQuery({ queryKey: ["org-members"], queryFn: () => api.get<Member[]>("/org/members"), enabled: showNew });
  const canCreate = !!me.data && (isTenantAdmin(me.data) || me.data.data_scope !== 1);
  const refresh = () => { void qc.invalidateQueries({ queryKey: ["assessments"] }); void qc.invalidateQueries({ queryKey: ["assessment"] }); };

  const create = useMutation({
    mutationFn: () => api.post("/assessments", {
      period, user_id: form.user_id,
      items: form.items.map((it) => ({ name: it.name, weight: it.weight })),
    }),
    onSuccess: () => { m.ok("考核表已创建（待自评）"); setShowNew(false); setForm({ user_id: "", items: [{ name: "", weight: "" }] }); refresh(); },
    onError: (e) => m.err(e, "创建失败"),
  });
  const score = useMutation({
    mutationFn: (vars: { id: string; kind: "self" | "score" }) =>
      api.post(`/assessments/${vars.id}/${vars.kind}`, { scores, comment: vars.kind === "score" ? comment || null : null }),
    onSuccess: () => { m.ok("评分已提交（加权总分由服务端计算）"); setScores({}); setComment(""); refresh(); },
    onError: (e) => m.err(e, "提交失败"),
  });
  const archive = useMutation({
    mutationFn: (id: string) => api.post(`/assessments/${id}/archive`),
    onSuccess: () => { m.ok("考核表已归档"); refresh(); },
    onError: (e) => m.err(e, "归档失败"),
  });

  const weightSum = form.items.reduce((s, it) => s + Number(it.weight || 0), 0);
  const d = detail.data?.data;
  return (
    <div className="space-y-4">
      <PageHead page="P25" title="考核表" desc="指标权重合计须为 100；自评由被考核人填写，经理评分后由服务端计算加权总分。"
        right={<><PeriodPicker value={period} onChange={setPeriod} />{canCreate && <button className={BTN} onClick={() => setShowNew(true)}>新建考核表</button>}</>} />
      <Notice msg={m.msg} />
      <div className={`${CARD} overflow-hidden`}>
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr><th className={TH}>被考核人</th><th className={TH}>经理</th><th className={TH}>自评总分</th><th className={TH}>经理评分</th><th className={TH}>状态</th><th className={TH}>创建时间</th><th className={TH}>操作</th></tr>
          </thead>
          <tbody>
            {(list.data?.data ?? []).map((a) => (
              <tr key={a.id} className="border-t hover:bg-gray-50">
                <td className={`${TD} font-medium`}>{a.user_name}</td>
                <td className={`${TD} text-gray-500`}>{a.manager_name ?? "-"}</td>
                <td className={TD}>{a.self_total ?? "-"}</td>
                <td className={TD}>{a.manager_total ?? "-"}</td>
                <td className={TD}><Badge tone={a.status === 3 ? "green" : a.status === 0 ? "amber" : "blue"}>{a.status_label}</Badge></td>
                <td className={`${TD} text-gray-500`}>{fmtTime(a.time)}</td>
                <td className={TD}><button className={BTN_PLAIN} onClick={() => setOpen(a)}>查看</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.isSuccess && !list.data.data.length && <div className="p-8 text-sm text-gray-400 text-center">{period} 暂无考核表</div>}
      </div>

      {open && d && (
        <WideModal title={`考核表 · ${d.user_name} · ${d.period}（${d.status_label}）`} onClose={() => setOpen(null)} width="max-w-3xl">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500">
              <tr><th className={TH}>指标项</th><th className={TH}>权重</th><th className={TH}>自评</th><th className={TH}>经理评分</th><th className={TH}>备注</th></tr>
            </thead>
            <tbody>
              {(d.items ?? []).map((it) => {
                return (
                  <tr key={it.id} className="border-t">
                    <td className={`${TD} font-medium`}>{it.name}</td>
                    <td className={`${TD} text-gray-500`}>{it.weight}%</td>
                    <td className={TD}>{d.can_self
                      ? <input type="number" min={0} max={100} className={`${INPUT} w-20`} value={scores[it.id] ?? ""} onChange={(e) => setScores({ ...scores, [it.id]: e.target.value })} />
                      : it.self_score ?? "-"}</td>
                    <td className={TD}>{d.can_score
                      ? <input type="number" min={0} max={100} className={`${INPUT} w-20`} value={scores[it.id] ?? ""} onChange={(e) => setScores({ ...scores, [it.id]: e.target.value })} />
                      : it.manager_score ?? "-"}</td>
                    <td className={`${TD} text-gray-500`}>{it.note ?? "-"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div className="flex gap-6 text-sm">
            <span>自评总分 <b>{d.self_total ?? "-"}</b></span>
            <span>经理总分 <b>{d.manager_total ?? "-"}</b></span>
          </div>
          {d.comment && <div className="text-sm text-gray-600">评语：{d.comment}</div>}
          {d.can_score && <textarea className={`${INPUT} w-full`} rows={2} placeholder="评语（可选）" value={comment} onChange={(e) => setComment(e.target.value)} />}
          <Notice msg={m.msg} />
          <div className="flex justify-end gap-2">
            {(d.can_self || d.can_score) && (
              <button className={BTN} disabled={score.isPending || (d.items ?? []).some((it) => scores[it.id] === undefined || scores[it.id] === "")}
                onClick={() => score.mutate({ id: d.id, kind: d.can_self ? "self" : "score" })}>
                {d.can_self ? "提交自评" : "提交经理评分"}
              </button>
            )}
            {d.can_archive && <button className={BTN_PLAIN} disabled={archive.isPending} onClick={() => archive.mutate(d.id)}>归档</button>}
            <button className={BTN_PLAIN} onClick={() => setOpen(null)}>关闭</button>
          </div>
        </WideModal>
      )}

      {showNew && (
        <WideModal title={`新建考核表 · ${period}`} onClose={() => setShowNew(false)}>
          <Notice msg={m.msg} />
          <select className={`${INPUT} w-full`} value={form.user_id} onChange={(e) => setForm({ ...form, user_id: e.target.value })}>
            <option value="">被考核人 *</option>
            {(members.data?.data ?? []).map((x) => <option key={x.membership_id} value={x.user_id}>{x.realname || x.user_id}</option>)}
          </select>
          {form.items.map((it, i) => (
            <div key={i} className="flex gap-2">
              <input className={`${INPUT} flex-1`} placeholder="指标项（如：签约额达成）" value={it.name}
                onChange={(e) => setForm({ ...form, items: form.items.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)) })} />
              <input className={`${INPUT} w-24`} type="number" min={0} max={100} placeholder="权重 %" value={it.weight}
                onChange={(e) => setForm({ ...form, items: form.items.map((x, j) => (j === i ? { ...x, weight: e.target.value } : x)) })} />
              <button className={BTN_PLAIN} disabled={form.items.length <= 1} onClick={() => setForm({ ...form, items: form.items.filter((_, j) => j !== i) })}>删</button>
            </div>
          ))}
          <div className="flex items-center justify-between text-xs">
            <span className={weightSum === 100 ? "text-green-700" : "text-red-600"}>权重合计 {weightSum}%{weightSum !== 100 && "（须为 100）"}</span>
            <button className={BTN_PLAIN} disabled={form.items.length >= 20} onClick={() => setForm({ ...form, items: [...form.items, { name: "", weight: "" }] })}>加一项</button>
          </div>
          <div className="flex justify-end gap-2">
            <button className={BTN_PLAIN} onClick={() => setShowNew(false)}>取消</button>
            <button className={BTN} disabled={!form.user_id || weightSum !== 100 || form.items.some((it) => !it.name) || create.isPending} onClick={() => create.mutate()}>创建</button>
          </div>
        </WideModal>
      )}
    </div>
  );
}
