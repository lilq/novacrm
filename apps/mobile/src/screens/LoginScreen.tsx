/** 登录 + 租户切换（I0 骨架：与 PC 同源接口）+ P47 注册引导入口。 */

import React, { useState } from "react";
import { View, Text, TextInput, TouchableOpacity, StyleSheet, ActivityIndicator, ScrollView } from "react-native";
import { apiPost } from "../api/client";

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

  const login = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiPost<LoginResult>("/auth/login", { email, password });
      onLogin(data.access_token, String(data.tenants[0]?.id ?? ""), data.tenants, data.refresh_token);
    } catch (e) {
      setError(e instanceof Error ? e.message : "登录失败");
    } finally {
      setLoading(false);
    }
  };

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.title}>NovaCRM</Text>
      <Text style={styles.subtitle}>登录工作区（与 PC 同源接口）</Text>
      {error && <Text style={styles.error}>{error}</Text>}
      <TextInput style={styles.input} placeholder="邮箱" value={email} onChangeText={setEmail} autoCapitalize="none" />
      <TextInput style={styles.input} placeholder="密码" value={password} onChangeText={setPassword} secureTextEntry />
      <TouchableOpacity style={styles.button} onPress={login} disabled={loading}>
        {loading ? <ActivityIndicator color="#fff" /> : <Text style={styles.buttonText}>登录</Text>}
      </TouchableOpacity>
      {onRegister && (
        <TouchableOpacity onPress={onRegister}>
          <Text style={{ color: "#2563eb", fontSize: 13, textAlign: "center", marginTop: 14 }}>没有工作区?创建新工作区(P47 注册引导)</Text>
        </TouchableOpacity>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flexGrow: 1, justifyContent: "center", padding: 24, backgroundColor: "#f5f6f8" },
  title: { fontSize: 28, fontWeight: "700", textAlign: "center", marginBottom: 4 },
  subtitle: { fontSize: 13, color: "#6b7280", textAlign: "center", marginBottom: 24 },
  error: { color: "#dc2626", backgroundColor: "#fef2f2", padding: 8, borderRadius: 8, marginBottom: 12, fontSize: 13 },
  input: { backgroundColor: "#fff", borderRadius: 10, padding: 12, marginBottom: 12, fontSize: 15 },
  button: { backgroundColor: "#2563eb", borderRadius: 10, padding: 14, alignItems: "center" },
  buttonText: { color: "#fff", fontWeight: "600" },
});
