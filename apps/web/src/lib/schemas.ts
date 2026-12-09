import { z } from "zod";

/**
 * 表单/请求 schema（W1.3）：RHF + zodResolver 的校验源。
 * 与后端字段对齐（如 crm_routes.LeadCreate）；跨端共享时再下沉 packages/shared。
 */
export const loginSchema = z.object({
  email: z.string().email("邮箱格式不正确"),
  password: z.string().min(8, "密码至少 8 位"),
});
export type LoginInput = z.infer<typeof loginSchema>;

export const leadCreateSchema = z.object({
  project_name: z.string().min(2).max(255),
  source_type: z.number().int().optional(),
  contact_mobile: z.string().max(32).optional(),
});
export type LeadCreateInput = z.infer<typeof leadCreateSchema>;
