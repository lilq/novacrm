/** Web API 客户端：共享实现见 packages/api-client；本文件只注入 Zustand/localStorage 与浏览器交互。 */

import { createApiClient, ApiError } from "@nova/api-client";
import { useAuthStore } from "@/stores/auth";

export { ApiError };

const client = createApiClient({
  baseUrl: "/api/v1",
  getState: () => {
    const st = useAuthStore.getState();
    return { token: st.token, tenantId: st.tenantId, refreshToken: st.refreshToken };
  },
  setRefreshed: (access, refresh) => {
    const st = useAuthStore.getState();
    useAuthStore.setState({ ...st, token: access, refreshToken: refresh } as never);
    localStorage.setItem("nova_auth", JSON.stringify({
      token: access, refreshToken: refresh, tenantId: st.tenantId,
      tenants: st.tenants, realname: st.realname,
    }));
  },
  onAuthLost: () => useAuthStore.getState().logout(),
  onMfaRequired: () => {
    if (!location.pathname.startsWith("/account")) location.href = "/account";
  },
  onStepUpRequired: () => window.prompt("该操作需要二次确认，请输入当前 MFA 验证码"),
});

/** Web 页面消费 {code,data,total} 的完整响应（历史契约）；上传仍直接返回 data。 */
export const api = {
  get: <T,>(path: string) => client.requestFull<T>("GET", path),
  post: <T,>(path: string, body?: unknown) => client.requestFull<T>("POST", path, body),
  patch: <T,>(path: string, body?: unknown) => client.requestFull<T>("PATCH", path, body),
  put: <T,>(path: string, body?: unknown) => client.requestFull<T>("PUT", path, body),
  del: <T,>(path: string) => client.requestFull<T>("DELETE", path),
  upload: <T,>(path: string, form: FormData) => client.upload<T>(path, form),
};
export const refreshNow = client.refreshNow;
