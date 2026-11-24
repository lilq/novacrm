/** 认证与租户上下文（Zustand 本地状态；token 不入 localStorage 以外的地方，I0 简化）。
 *
 * 租户 id 是雪花 ID（18 位），**全程按字符串保存**：登录接口以字符串返回，但顶栏切换曾写成
 * `switchTenant(Number(value))`——JS 数值一过 2^53 就丢精度，存下的 id 与真实租户差几位，
 * 之后每个请求的 X-Tenant-Id 都是错的（全部 403 TENANT.NOT_MEMBER）。I7 引入集团账户后
 * 「切换到集团租户」成了常用路径，实测暴露（PC 实机测试）。 */

import { create } from "zustand";

export interface TenantInfo {
  id: string;
  name: string;
  type: number;
  status: number;
}

interface AuthState {
  token: string | null;
  refreshToken: string | null;
  tenantId: string | null;
  tenants: TenantInfo[];
  realname: string | null;
  setSession: (t: { access_token: string; refresh_token: string; tenants: TenantInfo[]; user: { realname?: string } }) => void;
  switchTenant: (tenantId: string) => void;
  logout: () => void;
}

/** 规整持久化的登录态：租户 id 统一成字符串；当前租户不在列表里（旧版本被 Number() 改坏过的 id）则回落到第一个。 */
function normalize(raw: { token: string; refreshToken: string; tenantId: unknown; tenants: TenantInfo[]; realname: string | null } | null) {
  if (!raw) return null;
  const tenants = (raw.tenants ?? []).map((t) => ({ ...t, id: String(t.id) }));
  const cur = tenants.find((t) => t.id === String(raw.tenantId))?.id ?? tenants[0]?.id ?? null;
  return { ...raw, tenants, tenantId: cur };
}

const persisted = (() => {
  try {
    return normalize(JSON.parse(localStorage.getItem("nova_auth") || "null"));
  } catch {
    return null;
  }
})();

export const useAuthStore = create<AuthState>((set) => ({
  token: persisted?.token ?? null,
  refreshToken: persisted?.refreshToken ?? null,
  tenantId: persisted?.tenantId ?? persisted?.tenants?.[0]?.id ?? null,
  tenants: persisted?.tenants ?? [],
  realname: persisted?.realname ?? null,
  setSession: (t) => {
    const tenants = t.tenants.map((x) => ({ ...x, id: String(x.id) }));
    const state = { token: t.access_token, refreshToken: t.refresh_token, tenantId: tenants[0]?.id ?? null, tenants, realname: t.user.realname ?? null };
    localStorage.setItem("nova_auth", JSON.stringify(state));
    set(state);
  },
  switchTenant: (tenantId) => {
    const prev = JSON.parse(localStorage.getItem("nova_auth") || "{}");
    localStorage.setItem("nova_auth", JSON.stringify({ ...prev, tenantId }));
    set({ tenantId });
  },
  logout: () => {
    localStorage.removeItem("nova_auth");
    set({ token: null, refreshToken: null, tenantId: null, tenants: [], realname: null });
  },
}));
