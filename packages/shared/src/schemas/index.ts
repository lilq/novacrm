/**
 * 双端共享表单 schema（W1.3）：Web / Mobile 一致的校验源，基于 Zod。
 * 只放字段契约与错误文案，不含 UI；与后端字段对齐（auth / crm_routes.LeadCreate）。
 */
import { z } from "zod";

export const loginSchema = z.object({
  email: z.string().email("邮箱格式不正确"),
  password: z.string().min(8, "密码至少 8 位"),
});
export type LoginInput = z.infer<typeof loginSchema>;

export const registerSchema = z.object({
  tenant_name: z.string().min(2, "租户名至少 2 个字符").max(255),
  admin_name: z.string().min(1, "请填写管理员姓名"),
  admin_email: z.string().email("邮箱格式不正确"),
  admin_password: z.string().min(8, "密码至少 8 位"),
});
export type RegisterInput = z.infer<typeof registerSchema>;

export const leadCreateSchema = z.object({
  project_name: z.string().min(2, "名称至少 2 个字符").max(255),
  source_type: z.number().int().optional(),
  contact_mobile: z.string().max(32).optional(),
});
export type LeadCreateInput = z.infer<typeof leadCreateSchema>;

/** 线索导入逐行校验（W1.3）：确认导入前客户端兜底校验，与服务端 LeadCreate 同口径。 */
export const leadImportRowSchema = z.object({
  project_name: z.string().trim().min(2, "项目名称至少 2 字").max(255),
  contact_mobile: z.string().max(32).optional().or(z.literal("")),
});
export type LeadImportRow = z.infer<typeof leadImportRowSchema>;

/** AI 录入（P01 粘贴/语音）：最少 10 字才有识别价值——与后端 /ai/capture 的
 *  前置判定同口径，双端共用一份规则（阶段 2 B 波：此前该页在 web 侧手写 `raw.length < 10`，
 *  mobile 侧完全没有校验）。 */
export const aiCaptureSchema = z.object({
  raw_text: z.string().trim().min(10, "至少 10 个字才能识别"),
});
export type AiCaptureInput = z.infer<typeof aiCaptureSchema>;
