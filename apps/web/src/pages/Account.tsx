/** P51 账号与安全(I8 提前部分):个人资料(/auth/me)+ 改密(旧密码校验+强度+强制下线)
 *  + 会话管理(列表/强制下线/全部下线)。
 *  改密语义:除当前会话外全部失效(旧凭据可能已泄露);MFA/隐私同意记录随 I8/I9 完整版。 */
import { Button, Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, ApiError } from "@/api/client";
import { fmtTime } from "@/i18n";
import { isTenantAdmin, useMe } from "@/hooks/useMe";
import { Badge, BTN, BTN_PLAIN, CARD, INPUT, Notice, PageHead, TD, TH, useMsg } from "./i7ui";

interface SessionRow { sid: string; current: boolean; ua: string; ip: string; login_at: number; last_refreshed: number; expires_in_days: number }
interface ConsentRow { consent_type: string; action: string | null; granted: boolean; version: string | null; time: string | null; source: string }
const CONSENT_LABELS: Record<string, string> = {
  track: "行踪轨迹（外勤定位）", ocr: "拍照 OCR（名片/单据）", asr: "语音转写（拜访纪要）",
  contacts: "通讯录（选填）", privacy_policy: "隐私政策",
};

const SCOPES: Record<number, string> = { 1: "本人", 2: "本部门及以下", 3: "全租户" };

export default function Account() {
  const me = useMe();
  const qc = useQueryClient();
  const m = useMsg();
  const [pw, setPw] = useState({ old_password: "", new_password: "", confirm: "" });

  const sessions = useQuery({ queryKey: ["auth-sessions"], queryFn: () => api.get<SessionRow[]>("/auth/sessions"), retry: false });
  const consents = useQuery({ queryKey: ["consents"], queryFn: () => api.get<{ items: ConsentRow[] }>("/auth/consents"), retry: false });
  const [mfa, setMfa] = useState<{ secret: string; code: string; otpauthUri?: string }>({ secret: "", code: "" });
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);

  const mfaSetup = useMutation({
    mutationFn: () => api.post<{ otpauth_uri: string; secret: string }>("/auth/mfa/setup"),
    onSuccess: (d) => setMfa({ secret: d.data.secret, code: "", otpauthUri: d.data.otpauth_uri }),
    onError: (e) => m.err(e, "MFA 绑定失败"),
  });
  const mfaToggle = useMutation({
    mutationFn: (vars: { action: "enable" | "disable" }) =>
      api.post<{ recovery_codes?: string[] }>(`/auth/mfa/${vars.action}`, { code: mfa.code }),
    onSuccess: (d, vars) => {
      m.ok(vars.action === "enable" ? "MFA 已启用：下次登录需输入认证器验证码" : "MFA 已关闭");
      if (vars.action === "enable") setRecoveryCodes(d.data.recovery_codes ?? []);
      setMfa({ secret: "", code: "" });
      void qc.invalidateQueries({ queryKey: ["me"] });
    },
    onError: (e) => m.err(e, "MFA 操作失败"),
  });
  const regenRecovery = useMutation({
    mutationFn: () => api.post<{ recovery_codes: string[] }>("/auth/mfa/recovery-codes", { code: mfa.code }),
    onSuccess: (d) => { setRecoveryCodes(d.data.recovery_codes); m.ok("恢复码已重新生成，旧码全部作废"); },
    onError: (e) => m.err(e, "恢复码生成失败"),
  });
  const consentMut = useMutation({
    mutationFn: (vars: { type: string; action: "grant" | "revoke" }) =>
      api.post(`/auth/consents/${vars.type}/${vars.action}`),
    onSuccess: () => { m.ok("同意状态已留痕"); void qc.invalidateQueries({ queryKey: ["consents"] }); },
    onError: (e) => m.err(e, "操作失败"),
  });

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
          <div className="grid grid-cols-2 gap-y-1 text-muted-foreground">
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
          <Input className={INPUT} type="password" placeholder="当前密码" value={pw.old_password} onChange={(e) => setPw({ ...pw, old_password: e.target.value })} />
          <Input className={INPUT} type="password" placeholder="新密码(≥8 位含字母数字)" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} />
          <Input className={INPUT} type="password" placeholder="确认新密码" value={pw.confirm} onChange={(e) => setPw({ ...pw, confirm: e.target.value })} />
        </div>
        <div className="mt-2 text-xs text-muted-foreground">改密后除当前会话外全部强制下线(旧凭据可能已泄露);新密码强度校验 ≥8 位含字母数字,与注册口径一致。</div>
        <Button className={`${BTN} mt-2`} disabled={!pw.old_password || pw.new_password.length < 8 || change.isPending} onClick={() => change.mutate()}>
          {change.isPending ? "提交中…" : "修改密码"}
        </Button>
      </div>

      <div className={`${CARD} p-4 text-sm`}>
        <div className="font-medium mb-2">两步验证(MFA / TOTP)</div>
        {me.data?.mfa_enabled ? (
          <>
            <div className="text-green-700 mb-2">已启用——登录时需输入认证器验证码。</div>
            <div className="flex gap-2 items-center">
              <Input className={INPUT} placeholder="认证器当前验证码" value={mfa.code} onChange={(e) => setMfa({ ...mfa, code: e.target.value })} />
              <Button className={BTN_PLAIN} disabled={!mfa.code || mfaToggle.isPending} onClick={() => mfaToggle.mutate({ action: "disable" })}>关闭 MFA</Button>
              <Button className={BTN_PLAIN} disabled={!mfa.code || regenRecovery.isPending} onClick={() => regenRecovery.mutate()}>重新生成恢复码</Button>
            </div>
          </>
        ) : mfa.secret ? (
          <>
            <div className="text-xs text-muted-foreground mb-1">
              用认证器(App/Google Authenticator)扫码或手动输入密钥,然后输入 6 位验证码确认:
            </div>
            <div className="font-mono text-xs bg-sidebar text-sidebar-foreground rounded px-3 py-2 mb-2 break-all">{mfa.secret}</div>
            <div className="text-xs text-muted-foreground mb-2 break-all">{mfa.otpauthUri ?? ""}</div>
            <div className="flex gap-2 items-center">
              <Input className={INPUT} placeholder="6 位验证码" value={mfa.code} onChange={(e) => setMfa({ ...mfa, code: e.target.value })} />
              <Button className={BTN} disabled={!mfa.code || mfaToggle.isPending} onClick={() => mfaToggle.mutate({ action: "enable" })}>确认启用</Button>
              <Button className={BTN_PLAIN} onClick={() => setMfa({ secret: "", code: "" })}>取消</Button>
            </div>
          </>
        ) : (
          <Button className={BTN} onClick={() => mfaSetup.mutate()}>绑定两步验证</Button>
        )}
      </div>

      {recoveryCodes.length > 0 && (
        <div className={`${CARD} p-4 text-sm border-2 border-amber-300`}>
          <div className="font-medium mb-2 text-amber-700">恢复码（只显示这一次，请离线保存）</div>
          <div className="text-xs text-muted-foreground mb-2">
            认证器丢失时，每个恢复码可登录一次；使用后立即失效。关闭 MFA 会作废全部恢复码。
          </div>
          <div className="grid grid-cols-5 gap-2 font-mono text-xs">
            {recoveryCodes.map((c) => <span key={c} className="bg-sidebar text-sidebar-foreground rounded px-2 py-1 text-center">{c}</span>)}
          </div>
          <Button className={`${BTN} mt-3`} onClick={() => setRecoveryCodes([])}>我已保存</Button>
        </div>
      )}

      <div className={`${CARD} overflow-hidden`}>
        <div className="px-4 py-3 text-sm font-medium border-b">隐私与同意(逐项状态;撤回即停采集并删除已采集数据,append-only 留痕)</div>
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow><TableHead className={TH}>同意项</TableHead><TableHead className={TH}>状态</TableHead><TableHead className={TH}>版本</TableHead><TableHead className={TH}>最近操作</TableHead><TableHead className={TH}>操作</TableHead></TableRow>
          </TableHeader>
          <TableBody>
            {(consents.data?.data.items ?? []).map((c) => (
              <TableRow key={c.consent_type} className="border-t">
                <TableCell className={`${TD} font-medium`}>{CONSENT_LABELS[c.consent_type] ?? c.consent_type}</TableCell>
                <TableCell className={TD}><Badge tone={c.granted ? "green" : "gray"}>{c.granted ? "已同意" : "未同意/已撤回"}</Badge></TableCell>
                <TableCell className={TD}>{c.version ?? "-"}</TableCell>
                <TableCell className={`${TD} text-muted-foreground`}>{c.time ? fmtTime(c.time) : "-"}</TableCell>
                <TableCell className={TD}>
                  {c.granted
                    ? <Button className={BTN_PLAIN} onClick={() => consentMut.mutate({ type: c.consent_type, action: "revoke" })}>撤回</Button>
                    : <Button className={BTN_PLAIN} onClick={() => consentMut.mutate({ type: c.consent_type, action: "grant" })}>同意</Button>}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>

      <div className={`${CARD} overflow-hidden`}>
        <div className="px-4 py-3 text-sm font-medium border-b flex items-center justify-between">
          <span>登录会话(设备管理)</span>
          <Button className={BTN_PLAIN} disabled={revoke.isPending} onClick={() => revoke.mutate({ all: true })}>下线其他全部会话</Button>
        </div>
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow><TableHead className={TH}>设备(UA)</TableHead><TableHead className={TH}>IP</TableHead><TableHead className={TH}>登录时间</TableHead><TableHead className={TH}>最近刷新</TableHead><TableHead className={TH}>剩余有效期</TableHead><TableHead className={TH}>操作</TableHead></TableRow>
          </TableHeader>
          <TableBody>
            {(sessions.data?.data ?? []).map((s) => (
              <TableRow key={s.sid} className="border-t">
                <TableCell className={`${TD} max-w-md truncate`}>{s.ua || "-"}{s.current && <Badge tone="green">当前</Badge>}</TableCell>
                <TableCell className={TD}>{s.ip || "-"}</TableCell>
                <TableCell className={`${TD} text-muted-foreground`}>{s.login_at ? fmtTime(new Date(s.login_at * 1000).toISOString()) : "-"}</TableCell>
                <TableCell className={`${TD} text-muted-foreground`}>{s.last_refreshed ? fmtTime(new Date(s.last_refreshed * 1000).toISOString()) : "-"}</TableCell>
                <TableCell className={TD}>{s.expires_in_days} 天</TableCell>
                <TableCell className={TD}>
                  {!s.current && <Button className={BTN_PLAIN} onClick={() => revoke.mutate({ sid: s.sid })}>下线</Button>}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {sessions.isSuccess && !sessions.data.data.length && <div className="p-6 text-sm text-gray-400 text-center">暂无会话记录</div>}
      </div>
    </div>
  );
}
