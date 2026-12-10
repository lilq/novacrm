/** 登录 + 租户切换（I0 骨架：与 PC 同源接口）+ P47 注册引导入口。 */

import React, { useState } from "react";
import { View, Text, TextInput, TouchableOpacity, StyleSheet, ActivityIndicator, ScrollView } from "react-native";
import { loginSchema } from "@nova/shared/schemas";
import { ApiError, apiPost } from "../api/client";
import { colors, extraColors } from "../theme/tokens";

interface LoginResult {
  access_token: string;
  refresh_token: string;
  tenants: { id: string; name: string }[];  // 登录接口以字符串返回雪花 ID
  user: { realname?: string };
}

export default function LoginScreen({ onLogin, onRegister }: { onLogin: (token: string, tenantId: string, tenants: LoginResult["tenants"], refreshToken: string) => void; onRegister?: () => void }) {
  const [email, setEmail] = useState("demo@nova.cn");
  const [password, setPassword] = useState("Demo1234");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mfaCode, setMfaCode] = useState("");
  const [mfaNeeded, setMfaNeeded] = useState(false);
  const [showReset, setShowReset] = useState(false);
  const [resetToken, setResetToken] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [notice, setNotice] = useState<string | null>(null);

  const login = async () => {
    // 提交前校验与 web 同源（packages/shared/src/schemas）：邮箱格式 / 密码长度不发请求
    const parsed = loginSchema.safeParse({ email, password });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "请检查输入");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await apiPost<LoginResult>("/auth/login", {
        email, password, mfa_code: mfaCode || undefined,
      });
      onLogin(data.access_token, String(data.tenants[0]?.id ?? ""), data.tenants, data.refresh_token);
    } catch (e) {
      if (e instanceof ApiError && e.code === "AUTH.MFA_REQUIRED") {
        setMfaNeeded(true);
        setError("该账号已启用两步验证，请输入认证器验证码或恢复码");
      } else {
        setError(e instanceof Error ? e.message : "登录失败");
      }
    } finally {
      setLoading(false);
    }
  };

  const forgot = async () => {
    setError(null);
    setNotice(null);
    try {
      await apiPost("/auth/password/forgot", { email });
    } catch {
      /* 防枚举：无论邮箱是否存在都展示同一提示 */
    }
    setNotice("如果该邮箱可用，重置指引已发送；邮件中的链接可在 PC 浏览器打开，或把令牌粘贴到下方。");
  };

  const reset = async () => {
    setError(null);
    setNotice(null);
    if (newPassword.length < 8) {
      setError("新密码至少 8 位且含字母数字");
      return;
    }
    try {
      await apiPost("/auth/password/reset", { token: resetToken.trim(), new_password: newPassword });
      setNotice("密码已重置，请用新密码登录（旧会话已全部下线）");
      setShowReset(false);
      setResetToken("");
      setNewPassword("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "重置失败或链接已过期");
    }
  };

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.title}>NovaCRM</Text>
      <Text style={styles.subtitle}>登录工作区（与 PC 同源接口）</Text>
      {error && <Text style={styles.error}>{error}</Text>}
      {notice && <Text style={[styles.error, { color: extraColors.success, backgroundColor: "#f0fdf4" }]}>{notice}</Text>}
      <TextInput testID="login-email" style={styles.input} placeholder="邮箱" value={email} onChangeText={setEmail} autoCapitalize="none" />
      <TextInput testID="login-password" style={styles.input} placeholder="密码" value={password} onChangeText={setPassword} secureTextEntry />
      {mfaNeeded && (
        <TextInput style={styles.input} placeholder="MFA 验证码 / 恢复码" value={mfaCode} onChangeText={setMfaCode} autoCapitalize="characters" />
      )}
      <TouchableOpacity testID="login-btn" style={styles.button} onPress={login} disabled={loading}>
        {loading ? <ActivityIndicator color={extraColors.white} /> : <Text style={styles.buttonText}>登录</Text>}
      </TouchableOpacity>
      {onRegister && (
        <TouchableOpacity onPress={onRegister}>
          <Text style={{ color: colors.primary, fontSize: 13, textAlign: "center", marginTop: 14 }}>没有工作区?创建新工作区(P47 注册引导)</Text>
        </TouchableOpacity>
      )}
      <TouchableOpacity onPress={() => setShowReset(!showReset)}>
        <Text style={{ color: colors.primary, fontSize: 13, textAlign: "center", marginTop: 10 }}>忘记密码</Text>
      </TouchableOpacity>
      {showReset && (
        <View style={{ marginTop: 12 }}>
          <TouchableOpacity style={[styles.button, { backgroundColor: "#4b5563" }]} onPress={forgot}>
            <Text style={styles.buttonText}>发送重置指引到邮箱</Text>
          </TouchableOpacity>
          <TextInput style={styles.input} placeholder="重置令牌（邮件链接中的 token）" value={resetToken} onChangeText={setResetToken} autoCapitalize="none" />
          <TextInput style={styles.input} placeholder="新密码（≥8 位含字母数字）" value={newPassword} onChangeText={setNewPassword} secureTextEntry />
          <TouchableOpacity style={styles.button} onPress={reset} disabled={!resetToken || newPassword.length < 8}>
            <Text style={styles.buttonText}>重置密码</Text>
          </TouchableOpacity>
        </View>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flexGrow: 1, justifyContent: "center", padding: 24, backgroundColor: extraColors.surfaceAlt },
  title: { fontSize: 28, fontWeight: "700", textAlign: "center", marginBottom: 4 },
  subtitle: { fontSize: 13, color: colors.mutedForeground, textAlign: "center", marginBottom: 24 },
  error: { color: colors.destructive, backgroundColor: "#fef2f2", padding: 8, borderRadius: 8, marginBottom: 12, fontSize: 13 },
  input: { backgroundColor: extraColors.white, borderRadius: 10, padding: 12, marginBottom: 12, fontSize: 15 },
  button: { backgroundColor: colors.primary, borderRadius: 10, padding: 14, alignItems: "center" },
  buttonText: { color: extraColors.white, fontWeight: "600" },
});
