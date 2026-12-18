import { NavLink } from "react-router-dom";
import {
  Activity,
  Bot,
  CheckSquare,
  ClipboardList,
  LayoutDashboard,
  ScrollText,
  Server,
  Store,
  Users,
  Workflow,
} from "lucide-react";
import { useAuth } from "../../context/AuthContext";

const NAV_ITEMS = [
  { to: "/", label: "Store Overview", icon: LayoutDashboard, adminOnly: false },
  { to: "/copilot", label: "AI Copilot", icon: Bot, adminOnly: false },
  { to: "/approvals", label: "Approvals", icon: CheckSquare, adminOnly: false },
  { to: "/tasks", label: "Tasks & Execution", icon: ClipboardList, adminOnly: false },
  { to: "/monitoring", label: "Monitoring", icon: Activity, adminOnly: false },
  { to: "/activity-builder", label: "Activity Builder", icon: Workflow, adminOnly: false },
  { to: "/audit-logs", label: "Audit Logs", icon: ScrollText, adminOnly: false },
  { to: "/mcp", label: "MCP Governance", icon: Server, adminOnly: true },
  { to: "/users", label: "User Management", icon: Users, adminOnly: true },
];

export function Sidebar() {
  const { user } = useAuth();
  const isAdmin = user?.role === "Administrator";

  return (
    <aside className="flex w-64 shrink-0 flex-col border-r border-slate-200 bg-white">
      <div className="flex h-16 items-center gap-2.5 border-b border-slate-200 px-5">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white">
          <Store className="h-4 w-4" />
        </div>
        <div className="leading-tight">
          <div className="text-sm font-semibold text-slate-900">Store Manager</div>
          <div className="text-[11px] text-slate-500">Supervisor Console</div>
        </div>
      </div>

      <nav aria-label="Primary Navigation" className="flex-1 space-y-1 p-3">
        {NAV_ITEMS.filter((item) => !item.adminOnly || isAdmin).map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === "/"}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                  isActive
                    ? "bg-indigo-50 text-indigo-700"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{item.label}</span>
            </NavLink>
          );
        })}
      </nav>
    </aside>
  );
}

