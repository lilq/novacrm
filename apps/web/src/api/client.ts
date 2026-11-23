/** API 客户端：Bearer + X-Tenant-Id 头（TECH §7〔T4〕），响应 {code,data,total}。
 * 401 → 自动 refresh → 重试一次（TECH §7〔T4〕：access 15min + refresh 30 天一次性刷新）；刷新失败 → 回登录页。 */

import { useAuthStore } from "@/stores/auth";

export class ApiError extends Error {
  constructor(public code: string, public status: number, public detail?: unknown, message?: string) {
    // message 优先取服务端可读文案（errors[0]/message），错误码保留在 code 字段——
    // 否则用户只能看到 "KB.INVALID (422)" 这类内部码，可读回执（TOOLS §4）断在呈现层
    super(message ?? `${code} (${status})`);
  }
}

let refreshing: Promise<boolean> | null = null;

async function tryRefresh(): Promise<boolean> {
  const rt = useAuthStore.getState().refreshToken;
  if (!rt) return false;
  refreshing ??= (async () => {
    try {
      const resp = await fetch("/api/v1/auth/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: rt }),
      });
      if (!resp.ok) return false;
      const json = await resp.json();
      // 更新 store（保留租户选择）
      const st = useAuthStore.getState();
      const updated = { ...st, token: json.data.access_token, refreshToken: json.data.refresh_token } as never;
      useAuthStore.setState(updated);
      const persist = { token: json.data.access_token, refreshToken: json.data.refresh_token, tenantId: st.tenantId, tenants: st.tenants, realname: st.realname };
      localStorage.setItem("nova_auth", JSON.stringify(persist));
      return true;
    } catch {
      return false;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

/** WS 重连等「不经过 REST 401 拦截器」的入口用：主动续期 access token（修复过期 token 无限重连循环）。 */
export async function refreshNow(): Promise<boolean> {
  return tryRefresh();
}

async function request<T>(method: string, path: string, body?: unknown, retried = false): Promise<{ data: T; total?: number; unread?: number }> {
  const { token, tenantId } = useAuthStore.getState();
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (tenantId) headers["X-Tenant-Id"] = String(tenantId);
  const resp = await fetch(`/api/v1${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (resp.status === 401 && !retried && !path.startsWith("/auth/")) {
    if (await tryRefresh()) {
      return request<T>(method, path, body, true);
    }
    useAuthStore.getState().logout();
  }
  const json = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const d = json?.detail ?? json;
    const code = json?.code ?? d?.code ?? "COMMON.INTERNAL";
    const readable =
      (Array.isArray(d?.errors) && d.errors[0]) ||
      (typeof d?.message === "string" && d.message) ||
      (typeof d?.reason === "string" && d.reason) ||
      undefined;
    if (resp.status === 401) useAuthStore.getState().logout();
    throw new ApiError(code, resp.status, json, readable);
  }
  return { data: json.data as T, total: json.total, unread: json.unread };
}

export const api = {
  get: <T,>(path: string) => request<T>("GET", path),
  post: <T,>(path: string, body?: unknown) => request<T>("POST", path, body),
  patch: <T,>(path: string, body?: unknown) => request<T>("PATCH", path, body),
  put: <T,>(path: string, body?: unknown) => request<T>("PUT", path, body),
  del: <T,>(path: string) => request<T>("DELETE", path),
  /** multipart 上传（I6 统一闸门入口 POST /files）；401 刷新与错误契约与 JSON 请求一致。 */
  upload: async <T,>(path: string, form: FormData, retried = false): Promise<T> => {
    const { token, tenantId } = useAuthStore.getState();
    const headers: Record<string, string> = {}; // Content-Type 由浏览器按 multipart 边界生成
    if (token) headers.Authorization = `Bearer ${token}`;
    if (tenantId) headers["X-Tenant-Id"] = String(tenantId);
    const resp = await fetch(`/api/v1${path}`, { method: "POST", headers, body: form });
    if (resp.status === 401 && !retried) {
      if (await tryRefresh()) return api.upload<T>(path, form, true);
      useAuthStore.getState().logout();
    }
    const json = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const d = json?.detail ?? json;
      const code = json?.code ?? d?.code ?? "COMMON.INTERNAL";
      const readable =
        (Array.isArray(d?.errors) && (typeof d.errors[0] === "string" ? d.errors[0] : d.errors[0]?.msg)) ||
        (typeof d?.message === "string" && d.message) || undefined;
      if (resp.status === 401) useAuthStore.getState().logout();
      throw new ApiError(code, resp.status, json, readable);
    }
    return json.data as T;
  },
};
