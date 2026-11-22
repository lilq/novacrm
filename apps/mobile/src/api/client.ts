/** APP API 客户端：与 PC 同源契约；401 → 自动 refresh → 重试（TECH §7〔T4〕：access 15min + refresh 30 天一次性刷新）。 */

const BASE_URL = "http://127.0.0.1:18080/api/v1"; // 经 adb reverse tcp:18080→WSL nginx（mirrored 网络下 10.0.2.2 落 Windows 不可用）

let token: string | null = null;
let refreshToken: string | null = null;
let tenantId: number | null = null;
let onAuthLost: (() => void) | null = null;

export const session = {
  set(t: string, tid: number | null, rt?: string | null) {
    token = t;
    tenantId = tid;
    refreshToken = rt ?? null;
  },
  setAuthLostHandler(fn: () => void) {
    onAuthLost = fn;
  },
  clear() {
    token = null;
    refreshToken = null;
    tenantId = null;
  },
};

function headers(): Record<string, string> {
  const h: Record<string, string> = {};
  if (token) h.Authorization = `Bearer ${token}`;
  if (tenantId) h["X-Tenant-Id"] = String(tenantId);
  return h;
}

let refreshing: Promise<boolean> | null = null;

async function tryRefresh(): Promise<boolean> {
  if (!refreshToken) return false;
  refreshing ??= (async () => {
    try {
      const resp = await fetch(`${BASE_URL}/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!resp.ok) return false;
      const json = await resp.json();
      token = json.data.access_token;
      refreshToken = json.data.refresh_token;
      return true;
    } catch {
      return false;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

async function request<T>(method: string, path: string, body?: unknown, retried = false): Promise<T> {
  const resp = await fetch(`${BASE_URL}${path}`, {
    method,
    headers: { ...headers(), ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (resp.status === 401 && !retried && !path.startsWith("/auth/")) {
    // access 过期：自动刷新并重试一次（refresh 失败 → 回登录页）
    if (await tryRefresh()) {
      return request<T>(method, path, body, true);
    }
    onAuthLost?.();
  }
  const json = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const code = json?.detail?.code ?? json?.code ?? `HTTP ${resp.status}`;
    const msg = json?.detail?.message; // 503 KILL.RUNNING / LLM.UNAVAILABLE 等可解释信息
    throw new Error(msg ? `${msg}（${code}）` : code);
  }
  return json.data as T;
}

export const api = {
  get: <T,>(path: string) => request<T>("GET", path),
  post: <T,>(path: string, body?: unknown) => request<T>("POST", path, body),
};

/** 兼容旧调用方（Workbench/SimpleScreens/LoginScreen/LeadDetail 等） */
export async function apiGet<T>(path: string): Promise<T> {
  return request<T>("GET", path);
}

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  return request<T>("POST", path, body);
}
