/**
 * 表单/请求 schema（W1.3）：已下沉到 `@nova/shared/src/schemas`，此处保留再导出以兼容既有引用。
 * 新增校验一律改 `packages/shared/src/schemas`。
 */
export {
  loginSchema,
  registerSchema,
  leadCreateSchema,
} from "@nova/shared";
export type { LoginInput, RegisterInput, LeadCreateInput } from "@nova/shared";
