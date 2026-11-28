/** P51 账号与安全(I8 提前部分):个人资料(/auth/me)+ 改密(旧密码校验+强度+强制下线)
 *  + 会话管理(列表/强制下线/全部下线)。
 *  改密语义:除当前会话外全部失效(旧凭据可能已泄露);MFA/隐私同意记录随 I8/I9 完整版。 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";
import { isTenantAdmin, useMe } from "@/hooks/useMe";
import { Badge, BTN, BTN_PLAIN, CARD, INPUT, Notice, PageHead, TD, TH, useMsg } from "./i7ui";

interface SessionRow { sid: string; current: boolean; ua: string; ip: string; login_at: number; last_refreshed: number; expires_in_days: number }

const SCOPES: Record<number, string> = { 1: "本人", 2: "本部门及以下", 3: "全租户" };

export default function Account() {
  const me = useMe();
  const qc = useQueryClient();
  const m = useMsg();
  const [pw, setPw] = useState({ old_password: "", new_password: "", confirm: "" });

  const sessions = useQuery({ queryKey: ["auth-sessions"], queryFn: () => api.get<SessionRow[]>("/auth/sessions"), retry: false });

  const change = useMutation({
    mutationFn: () => {
      if (pw.new_password !== pw.confirm) throw new ApiError("COMMON.INVALID", 422, undefined, "两次输入的新密码不一致");
      return api.post("/auth/change-password", { old_password: pw.old_password, new_password: pw.new_password });
    },
    onSuccess: (d) => {
      m.ok(`密码已修改;除当前会话外已强制下线 ${(d.data as { revoked_sessions: string[] }).revoked_sessions.length} 个会话`);
      setPw({ old_password: "", new_password: "", confirm: "" });
      void qc.invalidateQueries({ queryKey: ["auth-sessions"] });
    },
    onError: (e) => m.err(e, "改密失败"),
  });
  const revoke = useMutation({
    mutationFn: (vars: { sid?: string; all?: boolean }) =>
      vars.all ? api.post("/auth/sessions/revoke-all") : api.post(`/auth/sessions/${vars.sid}/revoke`),
    onSuccess: () => { m.ok("已强制下线"); void qc.invalidateQueries({ queryKey: ["auth-sessions"] }); },
    onError: (e) => m.err(e, "下线失败"),
  });

  return (
    <div className="space-y-4">
      <PageHead page="P51" title="账号与安全" desc="个人资料 / 改密(除当前会话外强制下线) / 会话管理。MFA、隐私同意记录、数据密级随 I8/I9 完整版;端点登记见 AI 服务商页。" />
      <Notice msg={m.msg} />

      <div className={`${CARD} p-4 text-sm`}>
        <div className="font-medium mb-2">个人资料</div>
        {me.data && (
          <div className="grid grid-cols-2 gap-y-1 text-gray-600">
            <span>姓名:{me.data.realname ?? "-"}</span>
            <span>数据范围:{SCOPES[me.data.data_scope] ?? me.data.data_scope}{isTenantAdmin(me.data) ? "(租户管理员)" : ""}</span>
            <span>角色:{me.data.roles.join(" / ") || "-"}</span>
            {me.data.is_group && <span>集团角色:{me.data.group_roles.map((r) => r).join(" / ") || "-"}</span>}
          </div>
        )}
      </div>

      <div className={`${CARD} p-4 text-sm`}>
        <div className="font-medium mb-2">修改密码</div>
        <div className="grid grid-cols-3 gap-2">
          <input className={INPUT} type="password" placeholder="当前密码" value={pw.old_password} onChange={(e) => setPw({ ...pw, old_password: e.target.value })} />
          <input className={INPUT} type="password" placeholder="新密码(≥8 位含字母数字)" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} />
          <input className={INPUT} type="password" placeholder="确认新密码" value={pw.confirm} onChange={(e) => setPw({ ...pw, confirm: e.target.value })} />
        </div>
        <div className="mt-2 text-xs text-gray-500">改密后除当前会话外全部强制下线(旧凭据可能已泄露);新密码强度校验 ≥8 位含字母数字,与注册口径一致。</div>
        <button className={`${BTN} mt-2`} disabled={!pw.old_password || pw.new_password.length < 8 || change.isPending} onClick={() => change.mutate()}>
          {change.isPending ? "提交中…" : "修改密码"}
        </button>
      </div>

      <div className={`${CARD} overflow-hidden`}>
        <div className="px-4 py-3 text-sm font-medium border-b flex items-center justify-between">
          <span>登录会话(设备管理)</span>
          <button className={BTN_PLAIN} disabled={revoke.isPending} onClick={() => revoke.mutate({ all: true })}>下线其他全部会话</button>
        </div>
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr><th className={TH}>设备(UA)</th><th className={TH}>IP</th><th className={TH}>登录时间</th><th className={TH}>最近刷新</th><th className={TH}>剩余有效期</th><th className={TH}>操作</th></tr>
          </thead>
          <tbody>
            {(sessions.data?.data ?? []).map((s) => (
              <tr key={s.sid} className="border-t">
                <td className={`${TD} max-w-md truncate`}>{s.ua || "-"}{s.current && <Badge tone="green">当前</Badge>}</td>
                <td className={TD}>{s.ip || "-"}</td>
                <td className={`${TD} text-gray-500`}>{s.login_at ? fmtTime(new Date(s.login_at * 1000).toISOString()) : "-"}</td>
                <td className={`${TD} text-gray-500`}>{s.last_refreshed ? fmtTime(new Date(s.last_refreshed * 1000).toISOString()) : "-"}</td>
                <td className={TD}>{s.expires_in_days} 天</td>
                <td className={TD}>
                  {!s.current && <button className={BTN_PLAIN} onClick={() => revoke.mutate({ sid: s.sid })}>下线</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {sessions.isSuccess && !sessions.data.data.length && <div className="p-6 text-sm text-gray-400 text-center">暂无会话记录</div>}
      </div>
    </div>
  );
}
