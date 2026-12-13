/**
 * EV8 逐笔授权流程契约（self-evolving-agent-harness 对标；web/mobile 共享纯逻辑）。
 *
 * 原则：前端不读 flag——后端是唯一事实源。确认请求收到 423 STEPUP.* 即代表
 * 逐笔授权已启用：先调 authorize-challenge 签发绑定目标的一次性授权码（短过期），
 * 用户确认后携 `stepup_code` 重提。两端 UI 各自渲染（web Dialog / RN Modal），
 * 但判定与状态迁移必须走这里的同一套纯函数（TECH §9 双端 1:1）。
 */

// 本文件被 index.ts 在定义 ERROR_CODES 之后 re-export；若反过来 import "./index"
// 会形成循环依赖（vitest 下 ERROR_CODES 为 undefined）。这里直接落字面量，值必须与
// index.ts 的 ERROR_CODES 保持一致。
const STEPUP_REQUIRED = "STEPUP.REQUIRED";
const STEPUP_NO_GRANT = "STEPUP.NO_GRANT";
const STEPUP_CODE_MISMATCH = "STEPUP.CODE_MISMATCH";

/** 触发逐笔授权流程的服务端错误码（423 Locked）。 */
export const STEPUP_TRIGGER_CODES = [
  STEPUP_REQUIRED,
  STEPUP_NO_GRANT,
] as const;

/** 直接失败的错误码（不重试授权流程——码错/码过期按用户输入错误处理）。 */
export const STEPUP_FAIL_CODES = [STEPUP_CODE_MISMATCH] as const;

/** authorize-challenge 的响应形状（与 server/api/routes/ai_gov.py 契约一致）。 */
export interface StepupGrant {
  challenge: string;
  code: string;        // 展示给用户的一次性授权码（仅响应中出现一次）
  expires_in: number;  // 秒
  target: string;      // "plan:<id>" 形态，逐笔绑定
}

/** 该错误是否应打开「授权码确认」流程（缺码/无有效授权——用户尚未走完一次授权）。 */
export function isStepupChallenge(errorCode: string | undefined): boolean {
  return errorCode != null && (STEPUP_TRIGGER_CODES as readonly string[]).includes(errorCode);
}

/** 该错误是否为「用户输入的码无效」——提示重输，不重新签发（防枚举 + 码未过期可重试）。 */
export function isStepupCodeMismatch(errorCode: string | undefined): boolean {
  return errorCode === STEPUP_CODE_MISMATCH;
}

/** 待授权目标（确认对话框的状态）：进入流程后由双端 UI 持有。 */
export interface StepupPending {
  targetId: string;   // plan id
  grant?: StepupGrant;
}
