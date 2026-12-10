/** P22 外勤轨迹（I7，PRD §5.5）：按日查看本人轨迹；经理/管理员可查看下属当日轨迹与成员看板。
 *
 * 轨迹只由 APP 在工作时段内低频上报（PC 不采集）；采集前须取得**单独同意**，撤回即删除已采集轨迹；
 * 坐标精度 ≤50m（服务端强制对齐网格）、保留 90 天。PC 端只做展示与同意管理。 */
import { Button, Input, NativeSelect, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useMe } from "@/hooks/useMe";
import { Badge, BTN, BTN_PLAIN, CARD, INPUT, Notice, PageHead, Panel, TD, TH, errMsg, useMsg } from "./i7ui";

interface TrackStatus { consented: boolean; consent_version: string; consent_at: string | null; granted_version: string | null; retention_days: number; accuracy_m: number }
interface Daily { membership_id: string; date: string; count: number; points: { lat: number; lng: number; accuracy_m: number; at: string }[] }
interface Member { membership_id: string; user_id: string; realname: string; consented: boolean; points: number }

const localToday = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

/** 轨迹示意：把当日点位按外包框等比缩放到固定画布（不接地图底图，避免坐标外发给第三方）。 */
function TrackSketch({ points }: { points: { lat: number; lng: number }[] }) {
  const W = 520, H = 260, PAD = 16;
  if (!points.length) return null;
  const lats = points.map((p) => p.lat), lngs = points.map((p) => p.lng);
  const minLat = Math.min(...lats), maxLat = Math.max(...lats), minLng = Math.min(...lngs), maxLng = Math.max(...lngs);
  const spanX = Math.max(maxLng - minLng, 1e-6), spanY = Math.max(maxLat - minLat, 1e-6);
  const scale = Math.min((W - PAD * 2) / spanX, (H - PAD * 2) / spanY);
  const ox = (W - spanX * scale) / 2, oy = (H - spanY * scale) / 2;
  const xy = (p: { lat: number; lng: number }) => [ox + (p.lng - minLng) * scale, H - (oy + (p.lat - minLat) * scale)] as const;
  const path = points.map((p, i) => `${i ? "L" : "M"}${xy(p)[0].toFixed(1)} ${xy(p)[1].toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full bg-secondary rounded" role="img" aria-label="当日轨迹示意">
      <path d={path} fill="none" stroke="#2563eb" strokeWidth={2} />
      {points.map((p, i) => {
        const [x, y] = xy(p);
        const first = i === 0, last = i === points.length - 1;
        return <circle key={i} cx={x} cy={y} r={first || last ? 5 : 3} fill={first ? "#16a34a" : last ? "#dc2626" : "#2563eb"} />;
      })}
    </svg>
  );
}

export default function Track() {
  const me = useMe();
  const qc = useQueryClient();
  const m = useMsg();
  const [date, setDate] = useState(localToday());
  const [memberId, setMemberId] = useState("");
  const isManager = !!me.data && me.data.data_scope !== 1;

  const status = useQuery({ queryKey: ["track-status"], queryFn: () => api.get<TrackStatus>("/track/status"), retry: false });
  const members = useQuery({
    queryKey: ["track-members", date],
    queryFn: () => api.get<Member[]>(`/track/members?date=${date}`),
    enabled: isManager && !!status.data,
  });
  const daily = useQuery({
    queryKey: ["track-daily", date, memberId],
    queryFn: () => api.get<Daily>(`/track/daily?date=${date}${memberId ? `&membership_id=${memberId}` : ""}`),
    enabled: !!status.data?.data?.consented && (!memberId || isManager),
  });
  const consent = useMutation({
    mutationFn: (agree: boolean) => api.post<TrackStatus>("/track/consent", { agree }),
    onSuccess: (d) => {
      m.ok(d.data.consented ? "已单独同意行踪轨迹采集（可随时撤回）" : "已撤回同意：已采集的轨迹被删除，APP 停止上报");
      void qc.invalidateQueries({ queryKey: ["track-status"] });
      void qc.invalidateQueries({ queryKey: ["track-daily"] });
      void qc.invalidateQueries({ queryKey: ["track-members"] });
    },
    onError: (e) => m.err(e, "操作失败"),
  });

  const st = status.data?.data;
  const pts = daily.data?.data?.points ?? [];
  const memberName = (members.data?.data ?? []).find((x) => x.membership_id === memberId)?.realname;
  return (
    <div className="space-y-4">
      <PageHead page="P22" title="外勤轨迹" desc="轨迹由 APP 在工作时段内低频上报；这里只做查看与同意管理。坐标精度 ≤50m，保留 90 天，到期按日分区整体清除。" />
      <Notice msg={m.msg} />
      {status.isError && <Notice msg={{ kind: "err", text: errMsg(status.error, "外勤轨迹不可用") }} />}
      {st && (
        <Panel title="行踪轨迹的单独同意">
          <div className="p-4 text-sm space-y-2">
            <div className="flex items-center gap-2">
              <Badge tone={st.consented ? "green" : "gray"}>{st.consented ? "已同意" : "未同意"}</Badge>
              {st.consented && <span className="text-muted-foreground">同意时间 {st.consent_at ? new Date(st.consent_at).toLocaleString("zh-CN") : "-"} · 条款版本 {st.granted_version}</span>}
            </div>
            <div className="text-xs text-muted-foreground max-w-3xl">
              行踪轨迹属于敏感个人信息，采集须取得你的单独同意（不与隐私政策合并）。仅工作时段内每 5 分钟上报一次，
              坐标对齐到 50m 网格；仅你本人及你的经理/管理员可查看；保留 {st.retention_days} 天后清除。撤回同意即停止采集并删除已采集的轨迹。
            </div>
            <div>
              <Button className={st.consented ? BTN_PLAIN : BTN} disabled={consent.isPending}
                onClick={() => { if (st.consented && !window.confirm("撤回后将删除你已采集的全部轨迹，且 APP 停止上报。确认撤回？")) return; consent.mutate(!st.consented); }}>
                {st.consented ? "撤回同意" : "单独同意采集"}
              </Button>
            </div>
          </div>
        </Panel>
      )}
      {st?.consented && (
        <>
          <div className="flex flex-wrap gap-2 items-center text-sm">
            <Input type="date" className={INPUT} value={date} onChange={(e) => { setDate(e.target.value); setMemberId(""); }} />
            {isManager && (
              <NativeSelect className={INPUT} value={memberId} onChange={(e) => setMemberId(e.target.value)}>
                <option value="">我本人的轨迹</option>
                {(members.data?.data ?? []).map((x) => <option key={x.membership_id} value={x.membership_id}>{x.realname}（{x.points} 个点）</option>)}
              </NativeSelect>
            )}
            {daily.data && <span className="text-muted-foreground">{date} · {memberName ?? "本人"} 共 {daily.data.data.count} 个点</span>}
          </div>
          {isManager && !memberId && (
            <Panel title="当日有轨迹的成员（经理看板）">
              <Table className="w-full text-sm">
                <TableHeader className="bg-secondary text-muted-foreground"><TableRow><TableHead className={TH}>成员</TableHead><TableHead className={TH}>点位数</TableHead><TableHead className={TH}>操作</TableHead></TableRow></TableHeader>
                <TableBody>
                  {(members.data?.data ?? []).map((x) => (
                    <TableRow key={x.membership_id} className="border-t">
                      <TableCell className={TD}>{x.realname}</TableCell><TableCell className={TD}>{x.points}</TableCell>
                      <TableCell className={TD}><Button className={BTN_PLAIN} onClick={() => setMemberId(x.membership_id)}>查看轨迹</Button></TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              {members.isSuccess && !members.data.data.length && <div className="p-6 text-sm text-gray-400 text-center">{date} 没有成员上报轨迹</div>}
            </Panel>
          )}
          {(memberId ? isManager : true) && daily.isSuccess && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <Panel title="轨迹示意"><div className="p-3"><TrackSketch points={pts} /></div></Panel>
              <Panel title="点位明细">
                <Table className="w-full text-sm">
                  <TableHeader className="bg-secondary text-muted-foreground"><TableRow><TableHead className={TH}>时间</TableHead><TableHead className={TH}>纬度</TableHead><TableHead className={TH}>经度</TableHead><TableHead className={TH}>精度</TableHead></TableRow></TableHeader>
                  <TableBody>
                    {pts.map((p, i) => (
                      <TableRow key={i} className="border-t">
                        <TableCell className={TD}>{new Date(p.at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}</TableCell>
                        <TableCell className={`${TD} font-mono`}>{p.lat.toFixed(5)}</TableCell>
                        <TableCell className={`${TD} font-mono`}>{p.lng.toFixed(5)}</TableCell>
                        <TableCell className={`${TD} text-muted-foreground`}>≤{p.accuracy_m}m</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
                {!pts.length && <div className="p-6 text-sm text-gray-400 text-center">当日无轨迹点位</div>}
              </Panel>
            </div>
          )}
        </>
      )}
      <div className={`${CARD} p-4 text-xs text-muted-foreground`}>
        未同意时服务端拒收（TRACK.CONSENT_REQUIRED）；超出 90 天保留期的点不入库。轨迹不上传到任何第三方地图服务，示意图仅为相对位置。
      </div>
    </div>
  );
}
