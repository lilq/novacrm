/**
 * 表单/请求 schema（W1.3）：已下沉到 `@nova/shared/src/schemas`，此处保留再导出以兼容既有引用。
 * 通过**子路径** `@nova/shared/schemas` 引入，避免 zod 混入 `@nova/shared` 入口（移动端不打包 zod）。
 */
export {
  loginSchema,
  registerSchema,
  leadCreateSchema,
  leadImportRowSchema,
  aiCaptureSchema,
} from "@nova/shared/schemas";
export type { LoginInput, RegisterInput, LeadCreateInput, LeadImportRow, AiCaptureInput } from "@nova/shared/schemas";
