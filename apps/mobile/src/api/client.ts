/** APP API 客户端：与 PC 同源契约；401 → 自动 refresh → 重试（TECH §7〔T4〕：access 15min + refresh 30 天一次性刷新）。 */

const BASE_URL = "http://127.0.0.1:18080/api/v1"; // 经 adb reverse tcp:18080→WSL nginx（mirrored 网络下 10.0.2.2 落 Windows 不可用）

let token: string | null = null;
let refreshToken: string | null = null;
// 租户 id 是 18 位雪花 ID：按字符串保存（JS 数值一过 2^53 即丢精度，PC 端曾因 Number() 导致全部请求 403）
let tenantId: string | null = null;
let onAuthLost: (() => void) | null = null;

export const session = {
  set(t: string, tid: string | null, rt?: string | null) {
    token = t;
    tenantId = tid;
    refreshToken = rt ?? null;
  },
  /** WS 连接等需要直接读凭证的场景（TECH §7〔T13〕） */
  auth(): { token: string | null; tenantId: string | null } {
    return { token, tenantId };
  },
  wsUrl(): string {
    // adb reverse tcp:18080 → nginx 后，WS 与 REST 同宿主（ws:// 127.0.0.1:18080/ws）
    const q: string[] = [];
    if (token) q.push(`token=${token}`);
    if (tenantId) q.push(`X-Tenant-Id=${tenantId}`);
    return `ws://127.0.0.1:18080/ws${q.length ? `?${q.join("&")}` : ""}`;
  },
  setAuthLostHandler(fn: () => void) {
    onAuthLost = fn;
  },
  clear() {
    token = null;
    refreshToken = null;
    tenantId = null;
  },
  /** 显式登出：清凭证并触发回登录页（App 侧 authLost handler 负责 setAuthed(false)）。 */
  logout() {
    this.clear();
    onAuthLost?.();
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

/** WS 重连等「不经过 REST 401 拦截器」的入口用：主动续期 access token（防过期 token 无限重连）。 */
export async function refreshSession(): Promise<boolean> {
  return tryRefresh();
}

/** 带 code/detail 的业务错误（阶段闸门 STAGE.GATE_NOT_PASSED 的结构化 missing 在 detail.detail.missing）。 */
export class ApiError extends Error {
  constructor(message: string, public code: string, public detail?: unknown) {
    super(message);
  }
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
    const msg = json?.detail?.message ?? json?.detail?.errors?.[0]; // 503 KILL/LLM、闸门缺失等可解释信息
    throw new ApiError(msg ? `${msg}（${code}）` : code, code, json);
  }
  return json.data as T;
}

export const api = {
  get: <T,>(path: string) => request<T>("GET", path),
  post: <T,>(path: string, body?: unknown) => request<T>("POST", path, body),
  patch: <T,>(path: string, body?: unknown) => request<T>("PATCH", path, body),
  put: <T,>(path: string, body?: unknown) => request<T>("PUT", path, body),
  del: <T,>(path: string) => request<T>("DELETE", path),
  /** multipart 上传（I6 统一闸门 POST /files）；RN 的 FormData 文件形态为 {uri, name, type}。 */
  upload: async <T,>(path: string, form: FormData, retried = false): Promise<T> => {
    const resp = await fetch(`${BASE_URL}${path}`, { method: "POST", headers: headers(), body: form });
    if (resp.status === 401 && !retried) {
      if (await tryRefresh()) return api.upload<T>(path, form, true);
      onAuthLost?.();
    }
    const json = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const code = json?.detail?.code ?? json?.code ?? `HTTP ${resp.status}`;
      const msg = json?.detail?.message ?? (Array.isArray(json?.detail?.errors) ? json.detail.errors[0] : undefined);
      throw new ApiError(msg ? `${msg}（${code}）` : code, code, json);
    }
    return json.data as T;
  },
};

/** 兼容旧调用方（Workbench/SimpleScreens/LoginScreen/LeadDetail 等） */
export async function apiGet<T>(path: string): Promise<T> {
  return request<T>("GET", path);
}

/** 完整响应（含 total/unread 附带字段；Inbox 未读徽标等场景）。 */
export async function apiGetFull<T>(path: string): Promise<{ data: T; total?: number; unread?: number }> {
  const resp = await fetch(`${BASE_URL}${path}`, { headers: headers() });
  if (resp.status === 401 && (await tryRefresh())) return apiGetFull<T>(path);
  const json = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(json?.detail?.code ?? json?.code ?? `HTTP ${resp.status}`);
  return { data: json.data as T, total: json.total, unread: json.unread };
}

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  return request<T>("POST", path, body);
}

export async function apiDelete<T>(path: string): Promise<T> {
  return request<T>("DELETE", path);
}

export async function apiPatch<T>(path: string, body?: unknown): Promise<T> {
  return request<T>("PATCH", path, body);
}
