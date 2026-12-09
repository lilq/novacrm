import { describe, it, expect } from "vitest";

import { leadCreateSchema, loginSchema } from "./schemas";

describe("zod schemas (W1.3)", () => {
  it("login: valid vs invalid", () => {
    expect(loginSchema.safeParse({ email: "a@b.com", password: "12345678" }).success).toBe(true);
    expect(loginSchema.safeParse({ email: "not-an-email", password: "1" }).success).toBe(false);
  });

  it("lead create: project_name min length", () => {
    expect(leadCreateSchema.safeParse({ project_name: "A" }).success).toBe(false);
    expect(leadCreateSchema.safeParse({ project_name: "投标项目" }).success).toBe(true);
  });
});
