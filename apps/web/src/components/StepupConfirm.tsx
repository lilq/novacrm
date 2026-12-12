/** EV8 逐笔授权确认对话框（self-evolving-agent-harness 对标；web 端）。
 *
 * 流程（后端为唯一事实源，前端不读 flag）：Plan 确认收到 423 STEPUP.* → 调
 * authorize-challenge 签发绑定该 Plan 的一次性授权码（短过期）→ 展示码 → 用户抄写
 * 输入 → 确认请求携 `stepup_code` 原子消费。码与 plan 逐笔绑定、一次性、防重放。
 * flag off 时后端不会返回 423，本组件不会被触发——双端行为自然保持一致。
 */
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";

export function StepupConfirm({ planId, onConfirm, onCancel }: {
  planId: string;
  onConfirm: (code: string) => void;
  onCancel: () => void;
}) {
  const [typed, setTyped] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const grant = useQuery({
    queryKey: ["stepup-grant", planId],
    queryFn: () => api.post<{ code: string; expires_in: number }>(
      `/ai/gov/plans/${planId}/authorize-challenge`, {}),
    staleTime: Infinity,   // 授权码一次性：签发一次后不再重发（重开对话框换 key）
    gcTime: 0,
    retry: false,
  });
  const code = grant.data?.data?.code ?? "";
  // 卸载即作废：码已展示给用户但未消费，短过期自然作废（不留长期凭据）
  useEffect(() => () => setErr(null), []);

  const submit = () => {
    if (!typed.trim()) { setErr("请输入授权码"); return; }
    onConfirm(typed.trim());
  };

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onCancel(); }}>
      <DialogContent className="max-w-md" aria-describedby={undefined}>
        <DialogTitle>逐笔授权确认（EV8）</DialogTitle>
        <div className="space-y-3 text-sm">
          <p className="text-muted-foreground">
            该操作需要逐笔授权：下方授权码绑定当前待办（一次性、10 分钟内有效）。
            请抄写授权码完成确认，防止凭据被转发或重放。
          </p>
          <div className="rounded border bg-muted/40 px-3 py-2 font-mono text-lg tracking-widest text-center select-all">
            {grant.isLoading ? "签发中…" : code || "—"}
          </div>
          <Input
            value={typed}
            placeholder="输入上方授权码"
            onChange={(e) => { setTyped(e.target.value); setErr(null); }}
            onKeyDown={(e) => { if (e.key === "Enter") submit(); }}
            data-testid="stepup-code-input"
          />
          {err && <p className="text-destructive text-xs">{err}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" onClick={onCancel}>取消</Button>
            <Button size="sm" onClick={submit} data-testid="stepup-confirm-btn">确认并提交</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
