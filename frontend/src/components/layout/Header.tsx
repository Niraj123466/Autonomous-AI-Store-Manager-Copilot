import { useState } from "react";
import { LogOut, Menu } from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import { useStore } from "../../context/StoreContext";
import { Button } from "../common/Button";
import { StatusBadge } from "../common/StatusBadge";

export function Header({ onOpenMenu }: { onOpenMenu?: () => void }) {
  const { user, signOut } = useAuth();
  const { stores, activeStore, activeStoreId, selectStore } = useStore();
  const [signingOut, setSigningOut] = useState(false);

  return (
    <header className="flex min-h-16 flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-2 sm:px-6">
      <div className="flex min-w-0 flex-1 items-center gap-3">
        {onOpenMenu && (
          <button
            type="button"
            aria-label="Open navigation"
            onClick={onOpenMenu}
            className="shrink-0 rounded-lg border border-slate-300 bg-white p-1.5 text-slate-700 hover:bg-slate-50 md:hidden"
          >
            <Menu className="h-4 w-4" />
          </button>
        )}
        {user?.role === "Administrator" ? (
          <div className="flex min-w-0 flex-1 items-center gap-2">
            <label htmlFor="store-selector" className="label-text shrink-0 whitespace-nowrap">
              Active store:
            </label>
            <select
              id="store-selector"
              aria-label="Active Store"
              value={activeStoreId ?? ""}
              disabled={stores.length === 0}
              onChange={(e) => selectStore(e.target.value)}
              className="min-w-0 flex-1 truncate rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm font-medium text-slate-800 focus:border-indigo-500 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500 sm:max-w-md sm:flex-none"
            >
              {stores.length === 0 ? (
                <option value="">No stores available</option>
              ) : (
                stores.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.code})
                  </option>
                ))
              )}
            </select>
          </div>
        ) : (
          <div className="truncate text-sm font-medium text-slate-800">
            {activeStore ? `${activeStore.name} (${activeStore.code})` : "No store assigned"}
          </div>
        )}
      </div>

      <div className="flex shrink-0 items-center gap-3">
        {user && (
          <div className="flex items-center gap-2 text-sm">
            <span className="hidden font-medium whitespace-nowrap text-slate-800 sm:inline">
              {user.full_name}
            </span>
            <StatusBadge label={user.role} tone={user.role === "Administrator" ? "blue" : "slate"} />
          </div>
        )}
        <Button
          variant="secondary"
          size="md"
          loading={signingOut}
          loadingText="Signing out..."
          icon={<LogOut className="h-3.5 w-3.5" aria-hidden="true" />}
          onClick={async () => {
            if (signingOut) return;
            setSigningOut(true);
            try {
              await signOut(false);
            } finally {
              setSigningOut(false);
            }
          }}
        >
          Sign out
        </Button>
      </div>
    </header>
  );
}

