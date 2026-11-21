/** API 客户端：Bearer + X-Tenant-Id 头（TECH §7〔T4〕），响应 {code,data,total}。 */

import { useAuthStore } from "@/stores/auth";

export class ApiError extends Error {
  constructor(public code: string, public status: number, public detail?: unknown) {
    super(`${code} (${status})`);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<{ data: T; total?: number }> {
  const { token, tenantId } = useAuthStore.getState();
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (tenantId) headers["X-Tenant-Id"] = String(tenantId);
  const resp = await fetch(`/api/v1${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const json = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const code = json?.code ?? json?.detail?.code ?? "COMMON.INTERNAL";
    if (code === "AUTH.UNAUTHENTICATED" && token) useAuthStore.getState().logout();
    throw new ApiError(code, resp.status, json);
  }
  return { data: json.data as T, total: json.total };
}

export const api = {
  get: <T,>(path: string) => request<T>("GET", path),
  post: <T,>(path: string, body?: unknown) => request<T>("POST", path, body),
};
