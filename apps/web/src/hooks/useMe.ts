/** 当前主体（GET /auth/me，I7）：角色 / 数据范围 / 是否集团账户 / 集团角色与管辖范围。
 *
 * 只用于导航与操作入口的**呈现**——授权判定以服务端为准，隐藏入口不等于拦截。 */
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useAuthStore } from "@/stores/auth";

export interface Me {
  user_id: string;
  membership_id: string;
  realname: string;
  tenant_id: string;
  roles: string[];
  data_scope: number;
  is_group: boolean;
  group_roles: string[];
  managed_tenant_ids: string[];
  mfa_enabled?: boolean;
}

export const GROUP_ROLE_LABELS: Record<string, string> = {
  group_admin: "集团账户管理员",
  group_manager: "集团管理人员",
  group_approver: "集团审批人",
};

export function useMe() {
  const tenantId = useAuthStore((s) => s.tenantId);
  return useQuery({
    queryKey: ["me", tenantId],
    // api.get 返回响应信封 { data: T }；这里取出 data，调用方拿到的 me.data 即主体本身
    queryFn: async () => (await api.get<Me>("/auth/me")).data,
    staleTime: 60_000,
  });
}

/** 租户管理员（或全数据范围角色）。 */
export const isTenantAdmin = (me?: Me): boolean => !!me && (me.data_scope === 3 || me.roles.includes("tenant_admin"));

/** 集团账户管理员：成员 / 邀请 / 管辖范围的授予；默认**没有**集团数据权限（〔R8〕）。 */
export const isGroupAdmin = (me?: Me): boolean => !!me?.is_group && me.group_roles.includes("group_admin");

/** 集团管理/审批人员：在管辖范围内看集团视图、处理审批与仲裁。 */
export const isGroupManager = (me?: Me): boolean =>
  !!me?.is_group && (me.group_roles.includes("group_manager") || me.group_roles.includes("group_approver"));
