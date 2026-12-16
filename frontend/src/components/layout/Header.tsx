import { LogOut } from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import { useStore } from "../../context/StoreContext";
import { StatusBadge } from "../common/StatusBadge";

export function Header() {
  const { user, signOut } = useAuth();
  const { stores, activeStore, activeStoreId, selectStore } = useStore();

  return (
    <header className="flex h-16 items-center justify-between border-b border-slate-200 bg-white px-6">
      <div className="flex items-center gap-3">
        {user?.role === "Administrator" ? (
          <div className="flex items-center gap-2">
            <label htmlFor="store-selector" className="text-xs font-medium text-slate-500">
              Active Store:
            </label>
            <select
              id="store-selector"
              aria-label="Active Store"
              value={activeStoreId ?? ""}
              onChange={(e) => selectStore(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm font-medium text-slate-800 focus:border-indigo-500 focus:outline-none"
            >
              {stores.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.code})
                </option>
              ))}
            </select>
          </div>
        ) : (
          <div className="text-sm font-medium text-slate-800">
            {activeStore ? `${activeStore.name} (${activeStore.code})` : "No store assigned"}
          </div>
        )}
      </div>

      <div className="flex items-center gap-4">
        {user && (
          <div className="flex items-center gap-2 text-sm">
            <span className="font-medium text-slate-800">{user.full_name}</span>
            <StatusBadge label={user.role} tone={user.role === "Administrator" ? "blue" : "slate"} />
          </div>
        )}
        <button
          type="button"
          onClick={() => signOut(false)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          <LogOut className="h-3.5 w-3.5" />
          Sign out
        </button>
      </div>
    </header>
  );
}

