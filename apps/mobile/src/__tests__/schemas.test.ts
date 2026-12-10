/** 共享表单 schema 的双端同源断言（阶段 4.4）：
 *  mobile 侧提交前校验直接复用 `@nova/shared/schemas`，本用例锁定三处字段契约，
 *  防止两端各自手写校验后文案/阈值漂移（此前 mobile 登录页完全没有客户端校验）。
 */
import { leadImportRowSchema, loginSchema, registerSchema } from "@nova/shared/schemas";

describe("共享表单 schema（mobile 与 web 同源）", () => {
  it("登录：坏邮箱与短密码被拒，合法输入通过", () => {
    expect(loginSchema.safeParse({ email: "not-an-email", password: "Demo1234" }).success).toBe(false);
    expect(loginSchema.safeParse({ email: "demo@nova.cn", password: "1234567" }).success).toBe(false);
    expect(loginSchema.safeParse({ email: "demo@nova.cn", password: "Demo1234" }).success).toBe(true);
  });

  it("登录：错误文案与 web 一致（错误码为中文提示）", () => {
    const r = loginSchema.safeParse({ email: "demo@nova.cn", password: "123" });
    expect(r.success).toBe(false);
    if (!r.success) expect(r.error.issues[0]?.message).toBe("密码至少 8 位");
  });

  it("注册：租户名至少 2 字符、管理员密码至少 8 位", () => {
    expect(registerSchema.safeParse({
      tenant_name: "A", admin_name: "张三", admin_email: "a@b.cn", admin_password: "Demo1234",
    }).success).toBe(false);
    expect(registerSchema.safeParse({
      tenant_name: "演示集团", admin_name: "张三", admin_email: "a@b.cn", admin_password: "short",
    }).success).toBe(false);
    expect(registerSchema.safeParse({
      tenant_name: "演示集团", admin_name: "张三", admin_email: "a@b.cn", admin_password: "Demo1234",
    }).success).toBe(true);
  });

  it("导入行：项目名至少 2 字，空手机号视为未填", () => {
    expect(leadImportRowSchema.safeParse({ project_name: "A" }).success).toBe(false);
    const ok = leadImportRowSchema.safeParse({ project_name: "演示项目", contact_mobile: "" });
    expect(ok.success).toBe(true);
  });
});
