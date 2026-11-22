import { Routes, Route, NavLink, Navigate, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import i18n from "@/i18n";
import { useAuthStore } from "@/stores/auth";
import { api } from "@/api/client";
import { useQuery } from "@tanstack/react-query";
import { useWsEvents } from "@/hooks/useWsEvents";

import Login from "@/pages/Login";
import Register from "@/pages/Register";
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

const NAV = [
  { to: "/", labelKey: "nav.workbench", page: "P01" },
  { to: "/ask", labelKey: "nav.ask", page: "P02" },
  { to: "/inbox", labelKey: "nav.inbox", page: "P66" },
  { to: "/leads", labelKey: "nav.leads", page: "P03" },
  { to: "/pool", labelKey: "nav.pool", page: "P05" },
  { to: "/customers", labelKey: "nav.customers", page: "P07" },
  { to: "/opportunities", labelKey: "nav.opportunities", page: "P11" },
  { to: "/board", labelKey: "nav.board", page: "P12" },
  { to: "/tasks", labelKey: "nav.tasks", page: "P19" },
  { to: "/visits", labelKey: "nav.visits", page: "P21" },
  { to: "/org", labelKey: "nav.org", page: "P48" },
  { to: "/fields-flow", labelKey: "nav.fieldsFlow", page: "P49" },
  { to: "/knowledge", labelKey: "nav.knowledge", page: "P37" },
  { to: "/kb-review", labelKey: "nav.kbReview", page: "P38" },
  { to: "/kb-provenance", labelKey: "nav.kbProvenance", page: "P39" },
  { to: "/lead-import", labelKey: "nav.leadImport", page: "P06" },
  { to: "/bid", labelKey: "nav.bid", page: "P26" },
  { to: "/bid-library", labelKey: "nav.bidLibrary", page: "P32" },
  { to: "/contracts", labelKey: "nav.contracts", page: "P15" },
  { to: "/receivables", labelKey: "nav.receivables", page: "P16" },
  { to: "/invoices", labelKey: "nav.invoices", page: "P17" },
  { to: "/approvals", labelKey: "nav.approvals", page: "P18" },
  { to: "/ai-governance", labelKey: "nav.aiGov", page: "P44" },
  { to: "/ai-config", labelKey: "nav.aiConfig", page: "P50" },
  { to: "/settings", labelKey: "nav.settings", page: "P53" },
  { to: "/audit", labelKey: "nav.audit", page: "P54" },
  { to: "/ai-team", labelKey: "nav.aiTeam", page: "P41" },
];

function Shell({ children }: { children: React.ReactNode }) {
  const { t } = useTranslation();
  const { tenants, tenantId, switchTenant, realname, logout } = useAuthStore();
  const navigate = useNavigate();
  useWsEvents(); // WS 实时事件：notification 到达即刷新 Inbox 未读（断线 5s 重连 + last_event_id 补发）
  return (
    <div className="flex h-screen">
      <aside className="w-52 shrink-0 bg-gray-900 text-gray-100 flex flex-col">
        <div className="px-4 py-4 text-lg font-semibold border-b border-gray-700">{i18n.t("app.name")}</div>
        <nav className="flex-1 py-2">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.to === "/"}
              className={({ isActive }) =>
                `flex items-center justify-between px-4 py-2 text-sm ${isActive ? "bg-blue-600 text-white" : "hover:bg-gray-800"}`
              }
            >
              <span>{t(n.labelKey)}</span>
              <span className="text-[10px] text-gray-400">{n.page}</span>
            </NavLink>
          ))}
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
              onChange={(e) => switchTenant(Number(e.target.value))}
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
      <Route path="/tasks" element={<RequireAuth><Tasks /></RequireAuth>} />
      <Route path="/visits" element={<RequireAuth><Visits /></RequireAuth>} />
      <Route path="/org" element={<RequireAuth><Org /></RequireAuth>} />
      <Route path="/fields-flow" element={<RequireAuth><FieldsFlow /></RequireAuth>} />
      <Route path="/ask" element={<RequireAuth><Ask /></RequireAuth>} />
      <Route path="/knowledge" element={<RequireAuth><Knowledge /></RequireAuth>} />
      <Route path="/kb-review" element={<RequireAuth><PendingReview /></RequireAuth>} />
      <Route path="/kb-provenance" element={<RequireAuth><Provenance /></RequireAuth>} />
      <Route path="/settings" element={<RequireAuth><Settings /></RequireAuth>} />
      <Route path="/audit" element={<RequireAuth><AuditLogs /></RequireAuth>} />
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
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
