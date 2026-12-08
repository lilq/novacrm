import { Routes, Route, NavLink, Navigate, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import i18n from "@/i18n";
import { useAuthStore } from "@/stores/auth";
import { api } from "@/api/client";
import { useQuery } from "@tanstack/react-query";
import { useWsEvents } from "@/hooks/useWsEvents";
import { CmdK } from "@/pages/CmdK";
import AiQuality from "@/pages/AiQuality";

import Login from "@/pages/Login";
import Register from "@/pages/Register";
import ResetPassword from "@/pages/ResetPassword";
import Dashboard from "@/pages/Dashboard";
import Leads from "@/pages/Leads";
import LeadDetail from "@/pages/LeadDetail";
import Customers from "@/pages/Customers";
import Customer360 from "@/pages/Customer360";
import Opportunities from "@/pages/Opportunities";
import OpportunityDetail from "@/pages/OpportunityDetail";
import OpportunityBoard from "@/pages/OpportunityBoard";
import Tasks from "@/pages/Tasks";
import Visits from "@/pages/Visits";
import Org from "@/pages/Org";
import FieldsFlow from "@/pages/FieldsFlow";
import AuditLogs from "@/pages/AuditLogs";
import Security from "@/pages/Security";
import AiTeam from "@/pages/AiTeam";
import Approval from "@/pages/Approval";
import Contracts from "@/pages/Contracts";
import Bid from "@/pages/Bid";
import BidLibrary from "@/pages/BidLibrary";
import Receivables from "@/pages/Receivables";
import Invoices from "@/pages/Invoices";
import AiGovernance from "@/pages/AiGovernance";
import AiConfig from "@/pages/AiConfig";
import LeadImport from "@/pages/LeadImport";
import Inbox from "@/pages/Inbox";
import Pool from "@/pages/Pool";
import Settings from "@/pages/Settings";
import Ask from "@/pages/Ask";
import Knowledge from "@/pages/Knowledge";
import PendingReview from "@/pages/PendingReview";
import Provenance from "@/pages/Provenance";
import MergeCustomers from "@/pages/MergeCustomers";
import Collisions from "@/pages/Collisions";
import Track from "@/pages/Track";
import TargetTree from "@/pages/TargetTree";
import TargetBoard from "@/pages/TargetBoard";
import Assessments from "@/pages/Assessments";
import Reports from "@/pages/Reports";
import AskData from "@/pages/AskData";
import Memory from "@/pages/Memory";
import ApprovalFlows from "@/pages/ApprovalFlows";
import GroupHome from "@/pages/group/GroupHome";
import GroupApprovals from "@/pages/group/GroupApprovals";
import GroupReports from "@/pages/group/GroupReports";
import GroupBrowse from "@/pages/group/GroupBrowse";
import GroupTargets from "@/pages/group/GroupTargets";
import GroupCollisions from "@/pages/group/GroupCollisions";
import GroupMembers from "@/pages/group/GroupMembers";
import GroupAudit from "@/pages/group/GroupAudit";
import GroupAiGov from "@/pages/group/GroupAiGov";
import CalendarPage from "@/pages/Calendar";
import CollectionPage from "@/pages/Collection";
import AccountPage from "@/pages/Account";
import AiEndpointsPage from "@/pages/AiEndpoints";

const NAV = [
  { to: "/", labelKey: "nav.workbench", page: "P01" },
  { to: "/ask", labelKey: "nav.ask", page: "P02" },
  { to: "/inbox", labelKey: "nav.inbox", page: "P66" },
  { to: "/leads", labelKey: "nav.leads", page: "P03" },
  { to: "/pool", labelKey: "nav.pool", page: "P05" },
  { to: "/customers", labelKey: "nav.customers", page: "P07" },
  { to: "/customers/merge", labelKey: "nav.mergeCustomers", page: "P10" },
  { to: "/opportunities", labelKey: "nav.opportunities", page: "P11" },
  { to: "/board", labelKey: "nav.board", page: "P12" },
  { to: "/collisions", labelKey: "nav.collisions", page: "P14" },
  { to: "/calendar", labelKey: "nav.calendar", page: "P20" },
  { to: "/tasks", labelKey: "nav.tasks", page: "P19" },
  { to: "/visits", labelKey: "nav.visits", page: "P21" },
  { to: "/track", labelKey: "nav.track", page: "P22" },
  { to: "/targets", labelKey: "nav.targetTree", page: "P23" },
  { to: "/target-board", labelKey: "nav.targetBoard", page: "P24" },
  { to: "/assessments", labelKey: "nav.assessments", page: "P25" },
  { to: "/org", labelKey: "nav.org", page: "P48" },
  { to: "/fields-flow", labelKey: "nav.fieldsFlow", page: "P49" },
  { to: "/knowledge", labelKey: "nav.knowledge", page: "P37" },
  { to: "/kb-review", labelKey: "nav.kbReview", page: "P38" },
  { to: "/kb-provenance", labelKey: "nav.kbProvenance", page: "P39" },
  { to: "/lead-import", labelKey: "nav.leadImport", page: "P06" },
  { to: "/collection", labelKey: "nav.collection", page: "P68" },
  { to: "/bid", labelKey: "nav.bid", page: "P26" },
  { to: "/bid-library", labelKey: "nav.bidLibrary", page: "P32" },
  { to: "/contracts", labelKey: "nav.contracts", page: "P15" },
  { to: "/receivables", labelKey: "nav.receivables", page: "P16" },
  { to: "/invoices", labelKey: "nav.invoices", page: "P17" },
  { to: "/reports", labelKey: "nav.reports", page: "P35" },
  { to: "/ask-data", labelKey: "nav.askData", page: "P36" },
  { to: "/memory", labelKey: "nav.memory", page: "记忆" },
  { to: "/approvals", labelKey: "nav.approvals", page: "P18" },
  { to: "/ai-governance", labelKey: "nav.aiGov", page: "P44" },
  { to: "/ai-config", labelKey: "nav.aiConfig", page: "P50" },
  { to: "/ai-endpoints", labelKey: "nav.aiEndpoints", page: "P52" },
  { to: "/account", labelKey: "nav.account", page: "P51" },
  { to: "/settings", labelKey: "nav.settings", page: "P53" },
  { to: "/audit", labelKey: "nav.audit", page: "P54" },
  { to: "/security", labelKey: "nav.security", page: "SEC" },
  { to: "/ai-team", labelKey: "nav.aiTeam", page: "P41" },
];

// 集团页面：只在当前租户是集团账户（sys_tenant.type=2）时出现在导航里；P62 在任何租户下都可配置本租户审批流
const NAV_GROUP = [
  { to: "/group", labelKey: "nav.group", page: "P55" },
  { to: "/group/approvals", labelKey: "nav.groupApprovals", page: "P56" },
  { to: "/group/reports", labelKey: "nav.groupReports", page: "P57" },
  { to: "/group/browse", labelKey: "nav.groupBrowse", page: "P58" },
  { to: "/group/targets", labelKey: "nav.groupTargets", page: "P59" },
  { to: "/group/collisions", labelKey: "nav.groupCollisions", page: "P60" },
  { to: "/group/members", labelKey: "nav.groupMembers", page: "P61" },
  { to: "/group/audit", labelKey: "nav.groupAudit", page: "P63" },
  { to: "/group/ai-governance", labelKey: "nav.groupAiGov", page: "P64" },
];

function Shell({ children }: { children: React.ReactNode }) {
  const { t } = useTranslation();
  const { tenants, tenantId, switchTenant, realname, logout } = useAuthStore();
  const navigate = useNavigate();
  useWsEvents(); // WS 实时事件：notification 到达即刷新 Inbox 未读（断线 5s 重连 + last_event_id 补发）
  // C-R10：⌘K 全局搜索（P02 统一入口——跨对象 + KB，行级权限内结果）
  return (
    <div className="flex h-screen">
      <CmdK />
      <aside className="w-52 shrink-0 bg-gray-900 text-gray-100 flex flex-col">
        <div className="px-4 py-4 text-lg font-semibold border-b border-gray-700">{i18n.t("app.name")}</div>
        <nav className="flex-1 py-2 overflow-y-auto min-h-0">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end  /* 导航项都是叶子路由：精确匹配，避免 /customers 在 /customers/merge 上也被点亮 */
              className={({ isActive }) =>
                `flex items-center justify-between px-4 py-2 text-sm ${isActive ? "bg-blue-600 text-white" : "hover:bg-gray-800"}`
              }
            >
              <span>{t(n.labelKey)}</span>
              <span className="text-[10px] text-gray-400">{n.page}</span>
            </NavLink>
          ))}
          {/* 子公司视角也需要集团工作台入口（接入集团 / 开通集团账户），故不随集团导航隐藏 */}
          <NavLink to="/group" className={({ isActive }) =>
            `flex items-center justify-between px-4 py-2 text-sm ${isActive ? "bg-blue-600 text-white" : "hover:bg-gray-800"}`}>
            <span>{t("nav.group")}</span><span className="text-[10px] text-gray-400">P55</span>
          </NavLink>
          {tenants.find((x) => String(x.id) === String(tenantId))?.type === 2 && NAV_GROUP.filter((n) => n.to !== "/group").map((n) => (
            <NavLink key={n.to} to={n.to} className={({ isActive }) =>
              `flex items-center justify-between px-4 py-2 text-sm ${isActive ? "bg-blue-600 text-white" : "hover:bg-gray-800"}`}>
              <span>{t(n.labelKey)}</span><span className="text-[10px] text-gray-400">{n.page}</span>
            </NavLink>
          ))}
          <NavLink to="/approval-flows" className={({ isActive }) =>
            `flex items-center justify-between px-4 py-2 text-sm ${isActive ? "bg-blue-600 text-white" : "hover:bg-gray-800"}`}>
            <span>{t("nav.approvalFlows")}</span><span className="text-[10px] text-gray-400">P62</span>
          </NavLink>
        </nav>
        <div className="px-4 py-3 text-xs text-gray-400 border-t border-gray-700">
          <div>{realname ?? "已登录"}</div>
          <button className="mt-1 underline hover:text-white" onClick={() => { logout(); navigate("/login"); }}>{t("nav.logout")}</button>
        </div>
      </aside>
      <main className="flex-1 overflow-auto">
        <header className="h-12 bg-white border-b flex items-center justify-end gap-3 px-6">
          {tenants.length > 1 ? (
            <select
              className="text-sm border rounded px-2 py-1"
              value={tenantId ?? ""}
              onChange={(e) => switchTenant(e.target.value)}  /* 租户 id 是 18 位雪花 ID：不能 Number()，会丢精度 */
            >
              {tenants.map((t) => (
                <option key={t.id} value={t.id}>{t.name}</option>
              ))}
            </select>
          ) : (
            tenants[0] && <span className="text-sm text-gray-500">{tenants[0].name}</span>
          )}
        </header>
        <div className="p-6">{children}</div>
      </main>
    </div>
  );
}

function RequireAuth({ children }: { children: React.ReactNode }) {
  const token = useAuthStore((s) => s.token);
  if (!token) return <Navigate to="/login" replace />;
  return <Shell>{children}</Shell>;
}

export default function App() {
  useQuery({
    queryKey: ["health"],
    queryFn: () => api.get<{ status: string }>("/health"),
    enabled: !!useAuthStore.getState().token,
    refetchInterval: 60_000,
  });
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route path="/" element={<RequireAuth><Dashboard /></RequireAuth>} />
      <Route path="/inbox" element={<RequireAuth><Inbox /></RequireAuth>} />
      <Route path="/leads" element={<RequireAuth><Leads /></RequireAuth>} />
      <Route path="/leads/:id" element={<RequireAuth><LeadDetail /></RequireAuth>} />
      <Route path="/pool" element={<RequireAuth><Pool /></RequireAuth>} />
      <Route path="/customers" element={<RequireAuth><Customers /></RequireAuth>} />
      <Route path="/customers/:id" element={<RequireAuth><Customer360 /></RequireAuth>} />
      <Route path="/opportunities" element={<RequireAuth><Opportunities /></RequireAuth>} />
      <Route path="/opportunities/:id" element={<RequireAuth><OpportunityDetail /></RequireAuth>} />
      <Route path="/board" element={<RequireAuth><OpportunityBoard /></RequireAuth>} />
      <Route path="/calendar" element={<RequireAuth><CalendarPage /></RequireAuth>} />
      <Route path="/collection" element={<RequireAuth><CollectionPage /></RequireAuth>} />
      <Route path="/account" element={<RequireAuth><AccountPage /></RequireAuth>} />
      <Route path="/ai-endpoints" element={<RequireAuth><AiEndpointsPage /></RequireAuth>} />
      <Route path="/tasks" element={<RequireAuth><Tasks /></RequireAuth>} />
      <Route path="/visits" element={<RequireAuth><Visits /></RequireAuth>} />
      <Route path="/org" element={<RequireAuth><Org /></RequireAuth>} />
      <Route path="/fields-flow" element={<RequireAuth><FieldsFlow /></RequireAuth>} />
      <Route path="/ask" element={<RequireAuth><Ask /></RequireAuth>} />
      <Route path="/knowledge" element={<RequireAuth><Knowledge /></RequireAuth>} />
      <Route path="/kb-review" element={<RequireAuth><PendingReview /></RequireAuth>} />
      <Route path="/kb-provenance" element={<RequireAuth><Provenance /></RequireAuth>} />
      <Route path="/settings" element={<RequireAuth><Settings /></RequireAuth>} />
          <Route path="/ai-quality" element={<RequireAuth><AiQuality /></RequireAuth>} />
      <Route path="/audit" element={<RequireAuth><AuditLogs /></RequireAuth>} />
      <Route path="/security" element={<RequireAuth><Security /></RequireAuth>} />
      <Route path="/ai-team" element={<RequireAuth><AiTeam /></RequireAuth>} />
      <Route path="/lead-import" element={<RequireAuth><LeadImport /></RequireAuth>} />
      <Route path="/bid" element={<RequireAuth><Bid /></RequireAuth>} />
      <Route path="/bid-library" element={<RequireAuth><BidLibrary /></RequireAuth>} />
      <Route path="/contracts" element={<RequireAuth><Contracts /></RequireAuth>} />
      <Route path="/receivables" element={<RequireAuth><Receivables /></RequireAuth>} />
      <Route path="/invoices" element={<RequireAuth><Invoices /></RequireAuth>} />
      <Route path="/approvals" element={<RequireAuth><Approval /></RequireAuth>} />
      <Route path="/ai-governance" element={<RequireAuth><AiGovernance /></RequireAuth>} />
      <Route path="/ai-config" element={<RequireAuth><AiConfig /></RequireAuth>} />
      <Route path="/customers/merge" element={<RequireAuth><MergeCustomers /></RequireAuth>} />
      <Route path="/collisions" element={<RequireAuth><Collisions /></RequireAuth>} />
      <Route path="/track" element={<RequireAuth><Track /></RequireAuth>} />
      <Route path="/targets" element={<RequireAuth><TargetTree /></RequireAuth>} />
      <Route path="/target-board" element={<RequireAuth><TargetBoard /></RequireAuth>} />
      <Route path="/assessments" element={<RequireAuth><Assessments /></RequireAuth>} />
      <Route path="/reports" element={<RequireAuth><Reports /></RequireAuth>} />
      <Route path="/ask-data" element={<RequireAuth><AskData /></RequireAuth>} />
      <Route path="/memory" element={<RequireAuth><Memory /></RequireAuth>} />
      <Route path="/approval-flows" element={<RequireAuth><ApprovalFlows /></RequireAuth>} />
      <Route path="/group" element={<RequireAuth><GroupHome /></RequireAuth>} />
      <Route path="/group/approvals" element={<RequireAuth><GroupApprovals /></RequireAuth>} />
      <Route path="/group/reports" element={<RequireAuth><GroupReports /></RequireAuth>} />
      <Route path="/group/browse" element={<RequireAuth><GroupBrowse /></RequireAuth>} />
      <Route path="/group/targets" element={<RequireAuth><GroupTargets /></RequireAuth>} />
      <Route path="/group/collisions" element={<RequireAuth><GroupCollisions /></RequireAuth>} />
      <Route path="/group/members" element={<RequireAuth><GroupMembers /></RequireAuth>} />
      <Route path="/group/audit" element={<RequireAuth><GroupAudit /></RequireAuth>} />
      <Route path="/group/ai-governance" element={<RequireAuth><GroupAiGov /></RequireAuth>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
