/**
 * Web / Mobile 共享 API 客户端（TECH §9：packages/api-client）。
 *
 * 统一双端最容易漂移的四件事：
 * - Bearer + X-Tenant-Id 头、401 → 一次性 refresh → 重试一次
 * - 错误码/可读文案提取（含 step-up / MFA 冻结两个特殊分支）
 * - multipart 上传（浏览器 File 与 RN {uri,name,type} 由调用方组 FormData）
 * - {code,data,total,unread} 响应解包
 *
 * 不绑定 React/Zustand/RN：认证状态读写由各端注入（web 用 Zustand+localStorage，mobile 用内存变量）。
 */

import { ApiError, readableMessage } from "../../shared/src/index";

export { ApiError, ERROR_CODES, CONSENT_TYPES, readableMessage, wsProtocols } from "../../shared/src/index";
export type { ConsentType, KnownErrorCode } from "../../shared/src/index";
export { isStepupChallenge, isStepupCodeMismatch } from "../../shared/src/stepupFlow";
export type { StepupGrant, StepupPending } from "../../shared/src/stepupFlow";
// W1.4：OpenAPI 生成的 path/query/类型（pnpm --filter @nova/api-client gen 生成）
export type { components, paths } from "./generated";

export interface AuthSnapshot {
  token: string | null;
  tenantId: string | null;
  refreshToken?: string | null;
}

export interface ApiClientOptions {
  /** 例如 web 的 "/api/v1" 或 mobile 的 "http://127.0.0.1:18080/api/v1"。 */
  baseUrl: string;
  getState: () => AuthSnapshot;
  /** refresh 成功后的回写（更新 store / 内存变量）。 */
  setRefreshed: (accessToken: string, refreshToken: string) => void;
  onAuthLost?: () => void;
  onMfaRequired?: () => void;
  /** 返回当前 TOTP；返回 null 表示用户取消（调用方收到 AUTH.STEP_UP_REQUIRED）。 */
  onStepUpRequired?: () => Promise<string | null> | string | null;
  /** 双端文案格式不同：web 用默认，mobile 可返回 "文案（CODE）"。 */
  formatMessage?: (code: string, status: number, detail: unknown) => string | undefined;
  fetchImpl?: typeof fetch;
}

export interface FullResponse<T> {
  data: T;
  total?: number;
  unread?: number;
}

type Json = Record<string, unknown> | undefined;

export function createApiClient(options: ApiClientOptions) {
  const doFetch = options.fetchImpl ?? fetch;
  let refreshing: Promise<boolean> | null = null;

  function authHeaders(json: boolean, extra?: Record<string, string>): Record<string, string> {
    const state = options.getState();
    const headers: Record<string, string> = { ...(extra ?? {}) };
    if (json) headers["Content-Type"] = "application/json";
    if (state.token) headers.Authorization = `Bearer ${state.token}`;
    if (state.tenantId) headers["X-Tenant-Id"] = String(state.tenantId);
    return headers;
  }

  async function tryRefresh(): Promise<boolean> {
    if (!options.getState().refreshToken) return false;
    refreshing ??= (async () => {
      try {
        const resp = await doFetch(`${options.baseUrl}/auth/refresh`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: options.getState().refreshToken }),
        });
        if (!resp.ok) return false;
        const json = await resp.json().catch(() => ({}));
        const access = json?.data?.access_token;
        const refresh = json?.data?.refresh_token;
        if (typeof access !== "string" || typeof refresh !== "string") return false;
        options.setRefreshed(access, refresh);
        return true;
      } catch {
        return false;
      } finally {
        refreshing = null;
      }
    })();
    return refreshing;
  }

  function buildError(status: number, json: Json): ApiError {
    const detail = (json?.detail as Record<string, unknown> | undefined) ?? json;
    const code = String(json?.code ?? detail?.code ?? `HTTP ${status}`);
    const readable = options.formatMessage?.(code, status, detail) ?? readableMessage(detail);
    const error = new ApiError(code, status, json, readable);
    if (status === 401) options.onAuthLost?.();
    if (code === "AUTH.MFA_ENROLLMENT_REQUIRED") options.onMfaRequired?.();
    return error;
  }

  async function send(
    method: string,
    path: string,
    body?: unknown,
    retried = false,
    extra?: Record<string, string>,
    form?: FormData,
  ): Promise<{ resp: Response; json: Record<string, unknown> }> {
    const resp = await doFetch(`${options.baseUrl}${path}`, {
      method,
      headers: authHeaders(!form && body !== undefined, extra),
      body: form ?? (body === undefined ? undefined : JSON.stringify(body)),
    });
    if (resp.status === 401 && !retried && !path.startsWith("/auth/")) {
      if (await tryRefresh()) return send(method, path, body, true, extra, form);
      options.onAuthLost?.();
    }
    const json = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const error = buildError(resp.status, json);
      if (error.code === "AUTH.STEP_UP_REQUIRED" && !extra?.["X-MFA-Code"] && options.onStepUpRequired) {
        const code = await options.onStepUpRequired();
        if (code) return send(method, path, body, retried, { ...(extra ?? {}), "X-MFA-Code": code }, form);
      }
      throw error;
    }
    return { resp, json };
  }

  async function request<T>(method: string, path: string, body?: unknown,
                            extra?: Record<string, string>): Promise<T> {
    const { json } = await send(method, path, body, false, extra);
    return json.data as T;
  }

  async function requestFull<T>(method: string, path: string, body?: unknown): Promise<FullResponse<T>> {
    const { json } = await send(method, path, body);
    return { data: json.data as T, total: json.total as number | undefined,
             unread: json.unread as number | undefined };
  }

  async function upload<T>(path: string, form: FormData): Promise<T> {
    const { json } = await send("POST", path, undefined, false, undefined, form);
    return json.data as T;
  }

  const api = {
    get: <T,>(path: string) => request<T>("GET", path),
    post: <T,>(path: string, body?: unknown) => request<T>("POST", path, body),
    patch: <T,>(path: string, body?: unknown) => request<T>("PATCH", path, body),
    put: <T,>(path: string, body?: unknown) => request<T>("PUT", path, body),
    del: <T,>(path: string) => request<T>("DELETE", path),
    upload: <T,>(path: string, form: FormData) => upload<T>(path, form),
  };

  return {
    api,
    request,
    requestFull,
    upload,
    refreshNow: tryRefresh,
    apiGet: <T,>(path: string) => request<T>("GET", path),
    apiGetFull: <T,>(path: string) => requestFull<T>("GET", path),
    apiPost: <T,>(path: string, body?: unknown) => request<T>("POST", path, body),
    apiPut: <T,>(path: string, body?: unknown) => request<T>("PUT", path, body),
    apiPatch: <T,>(path: string, body?: unknown) => request<T>("PATCH", path, body),
    apiDelete: <T,>(path: string) => request<T>("DELETE", path),
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;
