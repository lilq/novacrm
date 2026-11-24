/** 集团页面上下文守卫：只有 X-Tenant-Id 指向集团账户（sys_tenant.type=2）时才渲染页面。
 *
 * 仅控制呈现——服务端对每个集团接口都做 is_group / 角色 / 管辖范围校验，这里的拦截不替代服务端判定。 */
import type { ReactNode } from "react";
import { isGroupAdmin, isGroupManager, useMe } from "../../hooks/useMe";
import { Notice } from "../i7ui";

export function GroupGate({ children, roles }: { children: ReactNode; roles?: ("admin" | "manager")[] }) {
  const me = useMe();
  if (me.isLoading || me.data === undefined) return <div className="text-sm text-gray-400">加载中…</div>;
  if (!me.data.is_group) {
    return <Notice msg={{ kind: "err", text: "请在集团账户上下文下操作：用右上角的租户切换进入集团账户。集团账户由租户管理员在「集团工作台」开通。" }} />;
  }
  const need = roles ?? [];
  if (need.includes("admin") && !need.includes("manager") && !isGroupAdmin(me.data)) {
    return <Notice msg={{ kind: "err", text: "仅集团账户管理员可访问此页。" }} />;
  }
  if (need.includes("manager") && !need.includes("admin") && !isGroupManager(me.data)) {
    return <Notice msg={{ kind: "err", text: "仅集团管理/审批人员可访问此页（集团账户管理员默认没有集团数据权限）。" }} />;
  }
  if (need.length === 2 && !isGroupAdmin(me.data) && !isGroupManager(me.data)) {
    return <Notice msg={{ kind: "err", text: "仅集团管理人员/账户管理员可访问此页。" }} />;
  }
  return <>{children}</>;
}
