/** 外勤轨迹（I7；P22 的 APP 侧）：单独同意、轨迹采集、今日轨迹与经理看板。
 *
 * 采集边界（页面上如实告知成员）：v1 是**前台采集**——只在本页打开且 App 处于前台时定位并上报，离开本页或
 * 切到后台即停止。后台持续定位须先通过 RN 后台定位技术验证（BUILD_ITERATIONS §1.1），未验证前不启用——
 * 按该条款降级并登记。坐标由服务端对齐到 50m 网格、保留 90 天；未取得单独同意时服务端拒收。 */

import React, { useCallback, useRef, useState } from "react";
import { ScrollView, View, Text, StyleSheet, TouchableOpacity, Alert, PermissionsAndroid, Platform } from "react-native";
import { useFocusEffect } from "@react-navigation/native";
import { EmptyState } from "../components/ui";
import Geolocation from "@react-native-community/geolocation";
import { apiGet, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface TrackStatus { consented: boolean; consent_version: string; consent_at: string | null; retention_days: number; accuracy_m: number }
interface Point { lat: number; lng: number; accuracy_m: number; at: string }
interface Daily { membership_id: string; date: string; count: number; points: Point[] }
interface Member { membership_id: string; realname: string; points: number }

const INTERVAL_MS = 5 * 60 * 1000;  // 上报周期（PRD §5.5：工作时段内每 5 分钟一批）
const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
const hm = (iso: string) => new Date(iso).toTimeString().slice(0, 5);

export default function TrackScreen() {
  const [status, setStatus] = useState<TrackStatus | null>(null);
  const [disabled, setDisabled] = useState(false);  // 403：租户未开启 APP 端能力
  const [daily, setDaily] = useState<Daily | null>(null);
  const [members, setMembers] = useState<Member[] | null>(null);  // null = 非经理（无团队看板权限）
  const [picked, setPicked] = useState<{ name: string; daily: Daily } | null>(null);
  const [collecting, setCollecting] = useState(false);
  const [sent, setSent] = useState(0);
  const [lastResult, setLastResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const active = useRef(false);  // 定时回调里读取「是否仍在采集」的最新值

  const uploadOnce = useCallback(async () => {
    Geolocation.getCurrentPosition(
      async (pos) => {
        if (!active.current) return;
        try {
          const r = await apiPost<{ accepted: number; rejected: number }>("/track/points", {
            points: [{ lat: pos.coords.latitude, lng: pos.coords.longitude, accuracy_m: Math.round(pos.coords.accuracy) }],
          });
          setSent((n) => n + r.accepted);
          setLastResult(`${hm(new Date().toISOString())} 已上报（入库 ${r.accepted} 个点）`);
          setDaily(await apiGet<Daily>(`/track/daily?date=${today()}`));
        } catch (e) {
          setLastResult(e instanceof Error ? e.message : "上报失败");
        }
      },
      (err) => setLastResult(err.message || "定位失败"),
      { enableHighAccuracy: true, timeout: 20000, maximumAge: 60000 },
    );
  }, []);

  const stop = useCallback(() => {
    active.current = false;
    if (timer.current) { clearInterval(timer.current); timer.current = null; }
    setCollecting(false);
  }, []);

  const start = useCallback(async () => {
    if (Platform.OS === "android") {
      const granted = await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.ACCESS_FINE_LOCATION!);
      if (granted !== PermissionsAndroid.RESULTS.GRANTED) { Alert.alert("需要定位权限", "未获得定位权限，无法采集轨迹。"); return; }
    }
    stop();
    active.current = true;
    setCollecting(true);
    void uploadOnce();                                   // 开始时立即定位上报一次
    timer.current = setInterval(uploadOnce, INTERVAL_MS); // 之后每 5 分钟一次（仅本页打开且 App 在前台时）
  }, [stop, uploadOnce]);

  const load = useCallback(async () => {
    setError(null);
    try {
      const st = await apiGet<TrackStatus>("/track/status");
      setDisabled(false);
      setStatus(st);
      if (st.consented) {
        setDaily(await apiGet<Daily>(`/track/daily?date=${today()}`));
        try {
          setMembers(await apiGet<Member[]>(`/track/members?date=${today()}`));  // 仅经理/管理员有权限
        } catch {
          setMembers(null);
        }
      }
    } catch (e) {
      if (e instanceof Error && e.message.includes("TRACK.DISABLED")) setDisabled(true);
      else setError(e instanceof Error ? e.message : "加载失败");
    }
  }, []);

  // 离开本页即停止采集：前台采集的边界，不在后台继续定位
  useFocusEffect(useCallback(() => {
    void load();
    return () => stop();
  }, [load, stop]));

  const agree = async () => {
    try {
      const st = await apiPost<TrackStatus>("/track/consent", { agree: true });
      setStatus(st);
      await load();
      await start();
    } catch (e) { Alert.alert("操作失败", e instanceof Error ? e.message : ""); }
  };

  const withdraw = () => {
    Alert.alert("撤回同意", "撤回后将删除你已采集的全部轨迹，并停止采集。确认撤回？", [
      { text: "取消", style: "cancel" },
      {
        text: "确认撤回", style: "destructive", onPress: async () => {
          stop();
          try {
            const st = await apiPost<TrackStatus>("/track/consent", { agree: false });
            setStatus(st);
            setDaily(null);
            setMembers(null);
            setSent(0);
          } catch (e) { Alert.alert("操作失败", e instanceof Error ? e.message : ""); }
        },
      },
    ]);
  };

  const openMember = async (m: Member) => {
    try {
      setPicked({ name: m.realname, daily: await apiGet<Daily>(`/track/daily?date=${today()}&membership_id=${m.membership_id}`) });
    } catch (e) { Alert.alert("加载失败", e instanceof Error ? e.message : ""); }
  };

  const PointList = ({ points }: { points: Point[] }) => (
    <View>
      {points.slice(-10).reverse().map((p, i) => (
        <View key={i} style={styles.pointRow}>
          <Text style={styles.rowTitle}>{hm(p.at)}</Text>
          <Text style={styles.meta}>精度 ≤{p.accuracy_m}m</Text>
        </View>
      ))}
      {!points.length && <EmptyState text="当日无轨迹点位" />}
    </View>
  );

  return (
    <ScrollView style={styles.container} contentContainerStyle={{ paddingBottom: 24 }}>
      {error && <Text style={styles.error}>{error}</Text>}
      {disabled && <Text style={styles.error}>外勤轨迹未开启（租户未启用 APP 端能力），请联系管理员。</Text>}

      {status && !disabled && (
        <View style={styles.card}>
          <Text style={styles.title}>行踪轨迹的单独同意</Text>
          <Text style={[styles.badge, status.consented ? styles.badgeOn : styles.badgeOff]}>
            {status.consented ? "已同意" : "未同意"}
          </Text>
          {status.consented && status.consent_at && (
            <Text style={styles.meta}>同意时间 {new Date(status.consent_at).toLocaleString("zh-CN")} · 条款版本 {status.consent_version}</Text>
          )}
          <Text style={styles.body}>
            行踪轨迹属于敏感个人信息，采集须取得你的单独同意（不与隐私政策合并）。工作时段内每 5 分钟上报一次，
            坐标对齐到 50m 网格；仅你本人及你的经理/管理员可查看；保留 {status.retention_days} 天后清除。撤回同意即停止采集并删除已采集的轨迹。
          </Text>
          <Text style={styles.note}>采集方式：仅「外勤轨迹」页打开且 App 在前台时定位上报，离开本页或切到后台即停止（v1 不做后台持续定位）。</Text>
          {status.consented ? (
            <TouchableOpacity style={styles.ghostButton} onPress={withdraw}><Text style={styles.ghostText}>撤回同意</Text></TouchableOpacity>
          ) : (
            <TouchableOpacity style={styles.primaryButton} onPress={agree}><Text style={styles.primaryText}>单独同意并开始采集</Text></TouchableOpacity>
          )}
        </View>
      )}

      {status?.consented && !disabled && (
        <View style={styles.card}>
          <Text style={styles.title}>轨迹采集</Text>
          <Text style={styles.body}>
            {collecting ? "采集中：每 5 分钟定位并上报一次（仅本页打开且 App 在前台时）。" : "当前未在采集。开始后请保持本页打开。"}
          </Text>
          <Text style={styles.meta}>本次已入库 {sent} 个点{lastResult ? ` · 最近：${lastResult}` : ""}</Text>
          <TouchableOpacity style={collecting ? styles.ghostButton : styles.primaryButton} onPress={collecting ? stop : () => void start()}>
            <Text style={collecting ? styles.ghostText : styles.primaryText}>{collecting ? "停止采集" : "开始采集"}</Text>
          </TouchableOpacity>
        </View>
      )}

      {daily && (
        <View style={styles.card}>
          <Text style={styles.title}>我的今日轨迹</Text>
          <Text style={styles.meta}>{daily.date} · 共 {daily.count} 个点</Text>
          <PointList points={daily.points} />
        </View>
      )}

      {members && (
        <View style={styles.card}>
          <Text style={styles.title}>团队今日轨迹（经理看板）</Text>
          {members.map((m) => (
            <TouchableOpacity key={m.membership_id} style={styles.pointRow} onPress={() => void openMember(m)}>
              <Text style={styles.rowTitle}>{m.realname}</Text>
              <Text style={styles.meta}>{m.points} 个点 ›</Text>
            </TouchableOpacity>
          ))}
          {!members.length && <EmptyState text="今天没有成员上报轨迹" />}
          {picked && (
            <View style={styles.picked}>
              <Text style={styles.rowTitle}>{picked.name} · {picked.daily.count} 个点</Text>
              <PointList points={picked.daily.points} />
            </View>
          )}
        </View>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: extraColors.surfaceAlt, padding: 16 },
  card: { backgroundColor: extraColors.white, borderRadius: 12, padding: 14, marginBottom: 12 },
  title: { fontSize: 15, fontWeight: "600", marginBottom: 6 },
  badge: { alignSelf: "flex-start", fontSize: 12, borderRadius: 6, paddingHorizontal: 8, paddingVertical: 2, marginBottom: 6 },
  badgeOn: { backgroundColor: extraColors.successBg, color: "#15803d" },
  badgeOff: { backgroundColor: colors.secondary, color: colors.mutedForeground },
  body: { fontSize: 13, color: extraColors.foregroundSoft, lineHeight: 20, marginBottom: 6 },
  note: { fontSize: 11, color: extraColors.subtle, lineHeight: 16, marginBottom: 8 },
  meta: { fontSize: 12, color: colors.mutedForeground, marginBottom: 8 },
  primaryButton: { backgroundColor: colors.primary, borderRadius: 10, padding: 12 },
  primaryText: { color: extraColors.white, fontSize: 14, fontWeight: "600", textAlign: "center" },
  ghostButton: { borderWidth: 1, borderColor: colors.border, backgroundColor: extraColors.white, borderRadius: 10, padding: 12 },
  ghostText: { color: extraColors.foregroundSoft, fontSize: 14, fontWeight: "600", textAlign: "center" },
  pointRow: { flexDirection: "row", justifyContent: "space-between", borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.secondary, paddingVertical: 8 },
  rowTitle: { fontSize: 14 },
  picked: { marginTop: 8, backgroundColor: extraColors.canvas, borderRadius: 8, padding: 10 },
  error: { color: colors.destructive, fontSize: 12, backgroundColor: "#fef2f2", padding: 8, borderRadius: 8, marginBottom: 8 },
});
