/** CC11 草稿逐词对比（移动端）：与 PC BidDiffPanel 同一接口；只读场景不显示应用按钮。 */
import React, { useState } from "react";
import { Pressable, Text, View } from "react-native";
import { ApiError, apiPost } from "../api/client";
import { DiffView } from "../components/aiui";
import type { DiffData } from "../components/aiui";
import { colors, extraColors } from "../theme/tokens";

export function BidDiffPanel({ oldText, newText, onApply }: {
  oldText: string; newText: string; onApply?: (text: string) => void;
}) {
  const [diff, setDiff] = useState<DiffData | null>(null);
  const [rejected, setRejected] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const compare = async () => {
    if (diff) { setDiff(null); setRejected([]); return; }
    setBusy(true); setErr(null);
    try {
      setDiff(await apiPost<DiffData>("/ai/artifacts/diff",
        { old_text: oldText, new_text: newText }));
      setRejected([]);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "对比失败");
    } finally { setBusy(false); }
  };
  const apply = async () => {
    setBusy(true);
    try {
      const r = await apiPost<{ text: string }>("/ai/artifacts/diff/apply",
        { old_text: oldText, new_text: newText, rejected_hunks: rejected });
      onApply?.(r.text);
      setDiff(null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "应用失败");
    } finally { setBusy(false); }
  };

  if (!newText.trim()) return null;
  return (
    <View style={{ marginTop: 6 }}>
      <Pressable onPress={() => void compare()} disabled={busy}>
        <Text style={{ fontSize: 11, color: "#4f46e5" }}>{diff ? "收起逐词对比" : "逐词对比上一版"}</Text>
      </Pressable>
      {err ? <Text style={{ fontSize: 11, color: colors.destructive }}>{err}</Text> : null}
      {diff && (
        <View style={{ marginTop: 4 }}>
          <DiffView data={diff} rejected={rejected} busy={busy}
            onToggle={(id) => setRejected((m) => m.includes(id) ? m.filter((x) => x !== id) : [...m, id])} />
          {onApply ? (
            <Pressable onPress={() => void apply()} disabled={busy}
              style={{ alignSelf: "flex-end", backgroundColor: extraColors.success, borderRadius: 4, paddingHorizontal: 10, paddingVertical: 4, marginTop: 6, opacity: busy ? 0.5 : 1 }}>
              <Text style={{ fontSize: 11, color: "#ffffff" }}>应用采纳结果</Text>
            </Pressable>
          ) : null}
        </View>
      )}
    </View>
  );
}
