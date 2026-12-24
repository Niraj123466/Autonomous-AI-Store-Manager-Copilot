import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as adminUsersApi from "../api/adminUsers";
import { ApiError } from "../api/client";
import { Button } from "../components/common/Button";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge } from "../components/common/StatusBadge";
import { useStore } from "../context/StoreContext";
import { useToast } from "../context/ToastContext";

export function UserManagementPage() {
  const { stores } = useStore();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [storeId, setStoreId] = useState(stores[0]?.id ?? "");
  const [error, setError] = useState<string | null>(null);

  const usersQuery = useQuery({
    queryKey: ["admin-users"],
    queryFn: adminUsersApi.listUsers,
  });

  const createMutation = useMutation({
    mutationFn: () =>
      adminUsersApi.createManager({
        email: email.trim(),
        full_name: fullName.trim(),
        password,
        store_id: storeId || stores[0]?.id || "",
      }),
    onSuccess: () => {
      setEmail("");
      setFullName("");
      setPassword("");
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["admin-users"] });
      toast.success("Manager created successfully.");
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : "Failed to create Manager.";
      setError(msg);
      toast.error(msg);
    },
  });

  const deactivateMutation = useMutation({
    mutationFn: (userId: string) => adminUsersApi.deactivateUser(userId),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["admin-users"] });
      toast.success("Manager account deactivated.");
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : "Failed to deactivate user.";
      setError(msg);
      toast.error(msg);
    },
  });

  function handleCreate(e: FormEvent) {
    e.preventDefault();
    if (createMutation.isPending) return;
    createMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="page-title">User Management</h1>
        <p className="page-subtitle">
          Add new store manager accounts and manage who has access.
        </p>
      </div>

      {error && <ErrorBanner message={error} />}

      <form
        onSubmit={handleCreate}
        className="grid gap-3 rounded-xl border border-slate-200 bg-white p-5 sm:grid-cols-2 lg:grid-cols-5"
      >
        <input
          type="email"
          aria-label="Manager email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="manager@store.example.com"
          className="min-w-0 rounded-lg border border-slate-300 px-3 py-2 text-sm"
        />
        <input
          type="text"
          aria-label="Manager full name"
          required
          value={fullName}
          onChange={(e) => setFullName(e.target.value)}
          placeholder="Full name"
          className="min-w-0 rounded-lg border border-slate-300 px-3 py-2 text-sm"
        />
        <input
          type="password"
          aria-label="Initial password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder="Initial password"
          className="min-w-0 rounded-lg border border-slate-300 px-3 py-2 text-sm"
        />
        <select
          aria-label="Assign Store"
          disabled={stores.length === 0}
          value={storeId || stores[0]?.id || ""}
          onChange={(e) => setStoreId(e.target.value)}
          className="min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm disabled:bg-slate-50 disabled:text-slate-500"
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
        <Button
          type="submit"
          disabled={stores.length === 0}
          loading={createMutation.isPending}
          loadingText="Creating manager..."
        >
          Create Manager
        </Button>
      </form>
      {stores.length === 0 && (
        <p className="text-xs text-amber-700">
          No stores exist in your organization yet. Create or assign a store before provisioning Managers.
        </p>
      )}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        {usersQuery.data?.items.length ? (
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold tracking-wide text-slate-600">
              <tr>
                <th className="px-4 py-3">Name</th>
                <th className="px-4 py-3">Email</th>
                <th className="px-4 py-3">Role</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {usersQuery.data.items.map((u) => (
                <tr key={u.id}>
                  <td className="px-4 py-3 font-medium text-slate-900">{u.full_name}</td>
                  <td className="px-4 py-3 text-slate-600">{u.email}</td>
                  <td className="px-4 py-3">
                    <StatusBadge label={u.role} />
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge label={u.is_active ? "active" : "inactive"} />
                  </td>
                  <td className="px-4 py-3">
                    {u.role === "Manager" && u.is_active && (
                      <Button
                        variant="danger"
                        size="sm"
                        loading={deactivateMutation.isPending && deactivateMutation.variables === u.id}
                        loadingText="Deactivating..."
                        disabled={deactivateMutation.isPending && deactivateMutation.variables !== u.id ? false : undefined}
                        onClick={() => {
                          if (deactivateMutation.isPending && deactivateMutation.variables === u.id) return;
                          deactivateMutation.mutate(u.id);
                        }}
                      >
                        Deactivate
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <div className="p-6">
            <EmptyState title="No users found" description="No user accounts found." />
          </div>
        )}
      </div>
    </div>
  );
}

