/** APP API 客户端：与 PC 同源契约（X-Tenant-Id + Bearer；BUILD_ITERATIONS §1.1「与 PC 同源接口」）。 */

const BASE_URL = "http://127.0.0.1:18080/api/v1"; // 经 adb reverse tcp:18080→WSL nginx（mirrored 网络下 10.0.2.2 落 Windows 不可用）

let token: string | null = null;
let tenantId: number | null = null;

export const session = {
  set(t: string, tid: number | null) {
    token = t;
    tenantId = tid;
  },
  clear() {
    token = null;
    tenantId = null;
  },
};

export async function apiGet<T>(path: string): Promise<T> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (tenantId) headers["X-Tenant-Id"] = String(tenantId);
  const resp = await fetch(`${BASE_URL}${path}`, { headers });
  const json = await resp.json();
  if (!resp.ok) throw new Error(json?.detail?.code ?? json?.code ?? `HTTP ${resp.status}`);
  return json.data as T;
}

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (tenantId) headers["X-Tenant-Id"] = String(tenantId);
  const resp = await fetch(`${BASE_URL}${path}`, { method: "POST", headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const json = await resp.json();
  if (!resp.ok) throw new Error(json?.detail?.code ?? json?.code ?? `HTTP ${resp.status}`);
  return json.data as T;
}
