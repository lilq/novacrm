/** P58 子公司只读浏览（I7）：集团管理/审批人员在管辖范围内浏览子公司的项目与客户。
 * 只出视图白名单列；请求参数不能扩大可见集合（越权租户按「不可见」处理）；**每次浏览逐次审计**。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { fmtTime } from "@/i18n";
import { isGroupManager, useMe } from "../../hooks/useMe";
import { BTN_PLAIN, CARD, INPUT, Notice, PageHead, TD, TH, errMsg, money } from "../i7ui";
import { GroupGate } from "./GroupGate";

interface Subsidiary { tenant_id: string; name: string }
interface Browse<T> { rows: T[]; page: number; page_size: number }
interface Opp { id: string; tenant_id: string; tenant_name: string; name: string; stage_code: string; end_type: number | null; estimate_amount: string | null; owner_name: string; collision_status: number; created_at: string }
interface Cust { id: string; tenant_id: string; tenant_name: string; name: string; owner_name: string; deal_status: number | null; created_at: string }

const STAGE: Record<string, string> = { valid: "有效项目", bidding: "投标中", opened: "已开标", won: "中标", lost: "失标", closed: "合同签订" };

export default function GroupBrowse() {
  const me = useMe();
  const [kind, setKind] = useState<"opportunity" | "customer">("opportunity");
  const [tenantId, setTenantId] = useState("");
  const [keyword, setKeyword] = useState("");
  const [page, setPage] = useState(1);

  const allowed = !!me.data && isGroupManager(me.data);
  const subs = useQuery({ queryKey: ["group-subsidiaries"], queryFn: () => api.get<Subsidiary[]>("/group/subsidiaries"), enabled: allowed });
  const data = useQuery({
    queryKey: ["group-browse", kind, tenantId, keyword, page],
    // 未选子公司时不带 tenant_id（空串会被服务端判 422）
    queryFn: () => api.get<Browse<Opp | Cust>>(`/group/browse/${kind}?${tenantId ? `tenant_id=${tenantId}&` : ""}keyword=${encodeURIComponent(keyword)}&page=${page}&page_size=50`),
    enabled: allowed,
  });
  const managed = new Set(me.data?.managed_tenant_ids ?? []);
  const tenants = (subs.data?.data ?? []).filter((s) => managed.has(s.tenant_id));

  return (
    <GroupGate roles={["manager"]}>
      <div className="space-y-4">
        <PageHead page="P58" title="子公司只读浏览" desc="只读：项目与客户的白名单字段；未审定报价、标书草稿、外勤轨迹、联系方式均不在视图内。每次浏览都会记入跨租户审计日志。" />
        <div className="flex flex-wrap gap-2 items-center text-sm">
          <NativeSelect className={INPUT} value={kind} onChange={(e) => { setKind(e.target.value as "opportunity" | "customer"); setPage(1); }}>
            <option value="opportunity">项目</option>
            <option value="customer">客户</option>
          </NativeSelect>
          <NativeSelect className={INPUT} value={tenantId} onChange={(e) => { setTenantId(e.target.value); setPage(1); }}>
            <option value="">全部管辖子公司</option>
            {tenants.map((t) => <option key={t.tenant_id} value={t.tenant_id}>{t.name}</option>)}
          </NativeSelect>
          <Input className={`${INPUT} w-56`} placeholder="按名称筛选" value={keyword} onChange={(e) => { setKeyword(e.target.value); setPage(1); }} />
          {data.data && <span className="text-muted-foreground">第 {data.data.data.page} 页 · 本页 {data.data.data.rows.length} 条</span>}
        </div>
        {data.isError && <Notice msg={{ kind: "err", text: errMsg(data.error, "浏览失败") }} />}
        <div className={`${CARD} overflow-hidden`}>
          {kind === "opportunity" ? (
            <Table className="w-full text-sm">
              <TableHeader className="bg-secondary text-muted-foreground">
                <TableRow><TableHead className={TH}>子公司</TableHead><TableHead className={TH}>项目</TableHead><TableHead className={TH}>阶段</TableHead><TableHead className={TH}>估算金额</TableHead><TableHead className={TH}>负责人</TableHead><TableHead className={TH}>撞单</TableHead><TableHead className={TH}>创建时间</TableHead></TableRow>
              </TableHeader>
              <TableBody>
                {(data.data?.data?.rows ?? []).map((r) => {
                  const o = r as Opp;
                  return (
                    <TableRow key={o.id} className="border-t hover:bg-secondary">
                      <TableCell className={TD}>{o.tenant_name}</TableCell>
                      <TableCell className={`${TD} font-medium`}>{o.name}</TableCell>
                      <TableCell className={TD}>{STAGE[o.stage_code] ?? o.stage_code}</TableCell>
                      <TableCell className={TD}>{o.estimate_amount ? `${money(o.estimate_amount)} 元` : "-"}</TableCell>
                      <TableCell className={TD}>{o.owner_name}</TableCell>
                      <TableCell className={TD}>{o.collision_status ? "待仲裁" : "-"}</TableCell>
                      <TableCell className={`${TD} text-muted-foreground`}>{fmtTime(o.created_at)}</TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          ) : (
            <Table className="w-full text-sm">
              <TableHeader className="bg-secondary text-muted-foreground">
                <TableRow><TableHead className={TH}>子公司</TableHead><TableHead className={TH}>客户</TableHead><TableHead className={TH}>负责人</TableHead><TableHead className={TH}>成交状态</TableHead><TableHead className={TH}>创建时间</TableHead></TableRow>
              </TableHeader>
              <TableBody>
                {(data.data?.data?.rows ?? []).map((r) => {
                  const c = r as Cust;
                  return (
                    <TableRow key={c.id} className="border-t hover:bg-secondary">
                      <TableCell className={TD}>{c.tenant_name}</TableCell>
                      <TableCell className={`${TD} font-medium`}>{c.name}</TableCell>
                      <TableCell className={TD}>{c.owner_name}</TableCell>
                      <TableCell className={TD}>{c.deal_status === 1 ? "已成交" : c.deal_status === 0 ? "未成交" : "-"}</TableCell>
                      <TableCell className={`${TD} text-muted-foreground`}>{fmtTime(c.created_at)}</TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
          {data.isSuccess && !data.data.data.rows.length && <div className="p-8 text-sm text-gray-400 text-center">没有可见记录（不在管辖范围内或无匹配）</div>}
        </div>
        <div className="flex gap-2">
          <Button className={BTN_PLAIN} disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</Button>
          <Button className={BTN_PLAIN} disabled={(data.data?.data?.rows.length ?? 0) < 50} onClick={() => setPage(page + 1)}>下一页</Button>
        </div>
      </div>
    </GroupGate>
  );
}
