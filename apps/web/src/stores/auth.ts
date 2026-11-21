/** 认证与租户上下文（Zustand 本地状态；token 不入 localStorage 以外的地方，I0 简化）。 */

import { create } from "zustand";

export interface TenantInfo {
  id: number;
  name: string;
  type: number;
  status: number;
}

interface AuthState {
  token: string | null;
  refreshToken: string | null;
  tenantId: number | null;
  tenants: TenantInfo[];
  realname: string | null;
  setSession: (t: { access_token: string; refresh_token: string; tenants: TenantInfo[]; user: { realname?: string } }) => void;
  switchTenant: (tenantId: number) => void;
  logout: () => void;
}

const persisted = (() => {
  try {
    return JSON.parse(localStorage.getItem("nova_auth") || "null") as
      | { token: string; refreshToken: string; tenantId: number | null; tenants: TenantInfo[]; realname: string | null }
      | null;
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
    const state = { token: t.access_token, refreshToken: t.refresh_token, tenantId: t.tenants[0]?.id ?? null, tenants: t.tenants, realname: t.user.realname ?? null };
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
