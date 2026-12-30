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
  X,
} from "lucide-react";
import { useAuth } from "../../context/AuthContext";

const NAV_ITEMS = [
  { to: "/", label: "Store Overview", icon: LayoutDashboard, adminOnly: false },
  { to: "/copilot", label: "AI Copilot", icon: Bot, adminOnly: false },
  { to: "/approvals", label: "Approvals", icon: CheckSquare, adminOnly: false },
  { to: "/tasks", label: "Tasks & Progress", icon: ClipboardList, adminOnly: false },
  { to: "/monitoring", label: "Store Monitoring", icon: Activity, adminOnly: false },
  { to: "/audit-logs", label: "Audit Logs", icon: ScrollText, adminOnly: false },
  { to: "/mcp", label: "Connected Systems (MCP)", icon: Server, adminOnly: true },
  { to: "/users", label: "User Management", icon: Users, adminOnly: true },
  { to: "/activity-builder", label: "Activity Builder", icon: Workflow, adminOnly: true },
];

export function Sidebar({
  mobileOpen = false,
  onClose,
}: {
  mobileOpen?: boolean;
  onClose?: () => void;
}) {
  const { user } = useAuth();
  const isAdmin = user?.role === "Administrator";

  const navContent = (
    <aside className="flex h-full w-64 shrink-0 flex-col border-r border-slate-200 bg-white">
      <div className="flex h-16 items-center justify-between border-b border-slate-200 px-5">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white">
            <Store className="h-4 w-4" />
          </div>
          <div className="leading-tight">
            <div className="text-sm font-semibold text-slate-900">Store Manager</div>
            <div className="text-xs text-slate-500">Store management</div>
          </div>
        </div>
        {onClose && (
          <button
            type="button"
            aria-label="Close navigation"
            onClick={onClose}
            className="rounded-md p-1 text-slate-500 hover:bg-slate-100 md:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      <nav aria-label="Primary Navigation" className="flex-1 space-y-1 p-3">
        {NAV_ITEMS.filter((item) => !item.adminOnly || isAdmin).map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === "/"}
              onClick={onClose}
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

  return (
    <>
      {/* Desktop persistent sidebar */}
      <div className="hidden md:flex md:shrink-0">{navContent}</div>

      {/* Mobile drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <div
            className="fixed inset-0 bg-slate-900/40"
            aria-hidden="true"
            onClick={onClose}
          />
          <div className="relative z-50 flex h-full">{navContent}</div>
        </div>
      )}
    </>
  );
}

