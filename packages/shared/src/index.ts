/**
 * Web / Mobile 共享契约（TECH §9：packages/shared 双端共享 TS 逻辑层）。
 *
 * 只放「两端必须一致、且不依赖 DOM/RN 运行时」的东西：错误码、同意类型、WS 子协议、ApiError。
 * 业务页面组件与平台 API 不在这里——它们分别在 apps/*。
 */

/** 客户端需要分支处理的错误码（服务端命名空间见 TECH §7〔T38〕）。 */
export const ERROR_CODES = {
  AUTH_UNAUTHENTICATED: "AUTH.UNAUTHENTICATED",
  AUTH_SESSION_REVOKED: "AUTH.SESSION_REVOKED",
  AUTH_MFA_REQUIRED: "AUTH.MFA_REQUIRED",
  AUTH_MFA_ENROLLMENT_REQUIRED: "AUTH.MFA_ENROLLMENT_REQUIRED",
  AUTH_STEP_UP_REQUIRED: "AUTH.STEP_UP_REQUIRED",
  AUTH_RATE_LIMITED: "AUTH.RATE_LIMITED",
  CONSENT_REQUIRED: "CONSENT.REQUIRED",
  EXPORT_BUSY: "EXPORT.BUSY",
  EGRESS_SECOND_CONFIRM_REQUIRED: "EGRESS.SECOND_CONFIRM_REQUIRED",
  KILL_RUNNING: "KILL.RUNNING",
  STEPUP_REQUIRED: "STEPUP.REQUIRED",           // EV8 逐笔授权：确认请求缺一次性授权码
  STEPUP_NO_GRANT: "STEPUP.NO_GRANT",           // 无有效授权（未签发/过期/已消费）
  STEPUP_CODE_MISMATCH: "STEPUP.CODE_MISMATCH", // 授权码无效或已失效
  PERM_DENIED: "PERM.DENIED",
  COMMON_NOT_FOUND: "COMMON.NOT_FOUND",
  COMMON_RATE_LIMITED: "COMMON.RATE_LIMITED",
  COMMON_INVALID: "COMMON.INVALID",
  COMMON_INTERNAL: "COMMON.INTERNAL",
} as const;

export type KnownErrorCode = (typeof ERROR_CODES)[keyof typeof ERROR_CODES];

/** 隐私同意类型（与 server/api/routes/auth.py 的 CONSENT_TYPES 对齐；PRD §8.1 C3）。 */
export const CONSENT_TYPES = ["track", "ocr", "asr", "contacts", "privacy_policy"] as const;
export type ConsentType = (typeof CONSENT_TYPES)[number];

/** 统一业务错误：code 保留服务端命名空间，message 为可读文案（TOOLS §4「拒绝必须带 reason」）。 */
export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly detail?: unknown;

  constructor(code: string, status: number, detail?: unknown, message?: string) {
    super(message ?? `${code} (${status})`);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.detail = detail;
  }
}

/** 从服务端 detail 里提取可读文案（兼容 string errors[] 与 {msg} 两种形态）。 */
export function readableMessage(detail: unknown): string | undefined {
  const d = detail as Record<string, unknown> | undefined;
  const errors = d?.errors;
  if (Array.isArray(errors) && errors.length > 0) {
    const first = errors[0] as unknown;
    if (typeof first === "string") return first;
    if (first && typeof first === "object" && "msg" in first) {
      const msg = (first as { msg?: unknown }).msg;
      if (typeof msg === "string") return msg;
    }
  }
  if (typeof d?.message === "string") return d.message;
  if (typeof d?.reason === "string") return d.reason;
  return undefined;
}

/** WS 子协议（令牌走子协议头）：双端共用。 */
export function wsProtocols(token: string | null): string[] {
  return token ? ["nova.v1", `nova.bearer.${token}`] : ["nova.v1"];
}

export * from "./ws";
export * from "./ai-ui";
export * from "./stepupFlow";
// 注意：`./schemas` **不**从此处导出——它依赖 zod，若随 index 进入移动端 bundle 会触发
// RN/Metro 无法转译的 ESM 语法（`export * as core`）。Web 侧按子路径 `@nova/shared/schemas` 引入。
