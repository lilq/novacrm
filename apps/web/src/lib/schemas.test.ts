import { describe, it, expect } from "vitest";

import { aiCaptureSchema, leadCreateSchema, loginSchema } from "./schemas";

describe("zod schemas (W1.3)", () => {
  it("login: valid vs invalid", () => {
    expect(loginSchema.safeParse({ email: "a@b.com", password: "12345678" }).success).toBe(true);
    expect(loginSchema.safeParse({ email: "not-an-email", password: "1" }).success).toBe(false);
  });

  it("lead create: project_name min length", () => {
    expect(leadCreateSchema.safeParse({ project_name: "A" }).success).toBe(false);
    expect(leadCreateSchema.safeParse({ project_name: "投标项目" }).success).toBe(true);
  });

  it("ai capture: min 10 chars after trim", () => {
    expect(aiCaptureSchema.safeParse({ raw_text: "  太 短  " }).success).toBe(false);
    expect(aiCaptureSchema.safeParse({ raw_text: "某集团发布数据中心招标，预算 800 万" }).success).toBe(true);
  });
});
