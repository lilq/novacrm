/** P10 客户合并（I7）：两条重复档案并成一条——来源客户的联系人/商机/合同/拜访/跟进/任务改挂到保留客户，
 *  空字段由来源补齐，来源客户进回收站（可恢复）。仅租户管理员可执行；执行前必须先看合并预览。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { isTenantAdmin, useMe } from "@/hooks/useMe";
import { BTN, BTN_PLAIN, CARD, INPUT, PageHead, TD, TH, Notice, useMsg } from "./i7ui";

interface Customer { id: string; customer_code: string; customer_name: string; owner_user_id: string | null; mobile_mask: string | null }
interface MergePreview {
  source: { id: string; name: string; code: string; mobile_mask: string | null; created_at: string };
  target: { id: string; name: string; code: string; mobile_mask: string | null; created_at: string };
  diff: { field: string; source: string | null; target: string | null; action: string }[];
  moving: Record<string, number>;
  staying: Record<string, number>;
}
interface MergeResult extends MergePreview { filled_fields: string[] }

const FIELD_LABELS: Record<string, string> = {
  customer_name: "客户名称", customer_code: "客户编码", mobile: "手机", address: "地址", region: "地区",
  social_credit_code: "统一社会信用代码", owner_user_id: "负责人", industry: "行业", level: "客户等级",
};
const OBJ_LABELS: Record<string, string> = {
  contacts: "联系人", opportunities: "商机", contracts: "合同", visits: "拜访", activities: "跟进", tasks: "任务",
};

export default function MergeCustomers() {
  const me = useMe();
  const m = useMsg();
  const [sourceId, setSourceId] = useState("");
  const [targetId, setTargetId] = useState("");
  const [keyword, setKeyword] = useState("");
  const [confirmed, setConfirmed] = useState(false);

  const customers = useQuery({
    queryKey: ["customers", keyword],
    queryFn: () => api.get<Customer[]>(`/customers?keyword=${encodeURIComponent(keyword)}&page_size=200`),
  });
  const preview = useQuery({
    queryKey: ["merge-preview", sourceId, targetId],
    queryFn: () => api.get<MergePreview>(`/customers/merge/preview?source_id=${sourceId}&target_id=${targetId}`),
    enabled: !!sourceId && !!targetId && sourceId !== targetId,
    retry: false,
  });
  const merge = useMutation({
    mutationFn: () => api.post<MergeResult>("/customers/merge", { source_id: sourceId, target_id: targetId }),
    onSuccess: (d) => {
      m.ok(`合并完成：${d.data.filled_fields.length} 个字段已补齐，来源客户已进回收站（可恢复）`);
      setSourceId("");
      setTargetId("");
      setConfirmed(false);
    },
    onError: (e) => m.err(e, "合并失败"),
  });

  const list = customers.data?.data ?? [];
  const name = (id: string) => list.find((c) => c.id === id)?.customer_name ?? id;
  const pick = (
    <div className={`${CARD} p-3 flex flex-wrap gap-2 items-end text-sm`}>
      <Input className={`${INPUT} w-40`} placeholder="按名称筛选" value={keyword} onChange={(e) => setKeyword(e.target.value)} />
      <label className="text-xs text-muted-foreground">
        来源客户（被合并）
        <NativeSelect className={`${INPUT} ml-2 w-52`} value={sourceId} onChange={(e) => { setSourceId(e.target.value); setConfirmed(false); }}>
          <option value="">选择</option>
          {list.filter((c) => c.id !== targetId).map((c) => <option key={c.id} value={c.id}>{c.customer_name} · {c.customer_code}</option>)}
        </NativeSelect>
      </label>
      <Button className={BTN_PLAIN} title="交换来源与保留" onClick={() => { setSourceId(targetId); setTargetId(sourceId); setConfirmed(false); }}>⇄ 交换</Button>
      <label className="text-xs text-muted-foreground">
        保留客户
        <NativeSelect className={`${INPUT} ml-2 w-52`} value={targetId} onChange={(e) => { setTargetId(e.target.value); setConfirmed(false); }}>
          <option value="">选择</option>
          {list.filter((c) => c.id !== sourceId).map((c) => <option key={c.id} value={c.id}>{c.customer_name} · {c.customer_code}</option>)}
        </NativeSelect>
      </label>
    </div>
  );

  if (me.data && !isTenantAdmin(me.data)) {
    return (
      <div className="space-y-4">
        <PageHead page="P10" title="客户合并" />
        <Notice msg={{ kind: "err", text: "仅租户管理员可合并客户" }} />
      </div>
    );
  }

  const p = preview.data?.data;
  return (
    <div className="space-y-4">
      <PageHead page="P10" title="客户合并" desc="来源客户的关联对象全部改挂到保留客户；合并留痕进入保留客户的时间线，来源客户可从回收站恢复。" />
      <Notice msg={m.msg} />
      {pick}
      {sourceId && targetId && sourceId === targetId && <Notice msg={{ kind: "err", text: "来源客户与保留客户不能是同一个" }} />}
      {preview.isError && <Notice msg={{ kind: "err", text: preview.error instanceof Error ? preview.error.message : "无法生成合并预览" }} />}
      {p && (
        <>
          <div className="grid grid-cols-2 gap-4">
            <div className={`${CARD} p-4 text-sm space-y-1`}>
              <div className="font-medium">来源 → 改挂后进回收站</div>
              <div>{p.source.name} <span className="text-gray-400">{p.source.code}</span></div>
              <div className="text-muted-foreground">建档 {fmtTime(p.source.created_at)}</div>
            </div>
            <div className={`${CARD} p-4 text-sm space-y-1`}>
              <div className="font-medium">保留</div>
              <div>{p.target.name} <span className="text-gray-400">{p.target.code}</span></div>
              <div className="text-muted-foreground">建档 {fmtTime(p.target.created_at)}</div>
            </div>
          </div>
          <div className={`${CARD} overflow-hidden`}>
            <Table className="w-full text-sm">
              <TableHeader className="bg-secondary text-muted-foreground">
                <TableRow><TableHead className={TH}>字段</TableHead><TableHead className={TH}>来源</TableHead><TableHead className={TH}>保留</TableHead><TableHead className={TH}>处理</TableHead></TableRow>
              </TableHeader>
              <TableBody>
                {p.diff.map((d) => (
                  <TableRow key={d.field} className="border-t">
                    <TableCell className={TD}>{FIELD_LABELS[d.field] ?? d.field}</TableCell>
                    <TableCell className={`${TD} text-muted-foreground`}>{d.source ?? "-"}</TableCell>
                    <TableCell className={TD}>{d.target ?? "-"}</TableCell>
                    <TableCell className={TD}>{d.action}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <div className={`${CARD} p-4 text-sm`}>
            <div className="font-medium mb-2">将改挂到保留客户的关联对象</div>
            <div className="flex flex-wrap gap-4">
              {Object.entries(p.moving).map(([k, v]) => (
                <span key={k} className={v ? "" : "text-gray-400"}>{OBJ_LABELS[k] ?? k} <b>{v}</b></span>
              ))}
            </div>
          </div>
          <div className="flex items-center gap-3 text-sm">
            <label className="flex items-center gap-2">
              <Input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
              我已核对预览，确认把「{name(sourceId)}」合并到「{name(targetId)}」
            </label>
            <Button className={BTN} disabled={!confirmed || merge.isPending} onClick={() => merge.mutate()}>
              {merge.isPending ? "合并中…" : "执行合并"}
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
