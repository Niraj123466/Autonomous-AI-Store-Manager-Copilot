import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { listStores } from "../api/stores";
import type { StoreDetail } from "../types/api";
import { useAuth } from "./AuthContext";

const ACTIVE_STORE_KEY = "asm_active_store_id";

interface StoreContextValue {
  stores: StoreDetail[];
  activeStoreId: string | null;
  activeStore: StoreDetail | null;
  isLoading: boolean;
  error: Error | null;
  selectStore: (storeId: string) => void;
}

const StoreContext = createContext<StoreContextValue | null>(null);

export function StoreProvider({ children }: { children: ReactNode }) {
  const { user, status } = useAuth();
  const [selectedStoreId, setSelectedStoreId] = useState<string | null>(() =>
    sessionStorage.getItem(ACTIVE_STORE_KEY)
  );

  const storesQuery = useQuery({
    queryKey: ["stores", user?.id],
    queryFn: () => listStores().then((r) => r.items),
    enabled: status === "authenticated" && !!user,
  });

  const stores = storesQuery.data ?? [];

  useEffect(() => {
    if (!user || stores.length === 0) {
      return;
    }
    if (user.role === "Manager") {
      const assigned = stores.find((s) => s.id === user.store_id) ?? stores[0];
      if (assigned) {
        setSelectedStoreId(assigned.id);
        sessionStorage.setItem(ACTIVE_STORE_KEY, assigned.id);
      }
      return;
    }

    const validSelected = stores.find((s) => s.id === selectedStoreId);
    if (!validSelected) {
      const preferred =
        (user.store_id ? stores.find((s) => s.id === user.store_id) : undefined) ?? stores[0];
      if (preferred) {
        setSelectedStoreId(preferred.id);
        sessionStorage.setItem(ACTIVE_STORE_KEY, preferred.id);
      }
    }
  }, [user, stores, selectedStoreId]);

  const selectStore = useCallback(
    (storeId: string) => {
      if (user?.role !== "Administrator") {
        return;
      }
      if (stores.some((s) => s.id === storeId)) {
        setSelectedStoreId(storeId);
        sessionStorage.setItem(ACTIVE_STORE_KEY, storeId);
      }
    },
    [user?.role, stores]
  );

  const activeStore = stores.find((s) => s.id === selectedStoreId) ?? stores[0] ?? null;
  const activeStoreId = activeStore?.id ?? null;

  return (
    <StoreContext.Provider
      value={{
        stores,
        activeStoreId,
        activeStore,
        isLoading: storesQuery.isLoading,
        error: storesQuery.error as Error | null,
        selectStore,
      }}
    >
      {children}
    </StoreContext.Provider>
  );
}

export function useStore(): StoreContextValue {
  const ctx = useContext(StoreContext);
  if (!ctx) {
    throw new Error("useStore must be used within StoreProvider");
  }
  return ctx;
}

