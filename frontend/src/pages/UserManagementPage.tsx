import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as adminUsersApi from "../api/adminUsers";
import { ApiError } from "../api/client";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StatusBadge } from "../components/common/StatusBadge";
import { useStore } from "../context/StoreContext";

export function UserManagementPage() {
  const { stores } = useStore();
  const queryClient = useQueryClient();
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
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Failed to create Manager."),
  });

  const deactivateMutation = useMutation({
    mutationFn: (userId: string) => adminUsersApi.deactivateUser(userId),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Failed to deactivate user."),
  });

  function handleCreate(e: FormEvent) {
    e.preventDefault();
    createMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">User Management</h1>
        <p className="text-sm text-slate-500">
          Provision Manager accounts and manage active organization users.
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
        <button
          type="submit"
          disabled={createMutation.isPending || stores.length === 0}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          Create Manager
        </button>
      </form>
      {stores.length === 0 && (
        <p className="text-xs text-amber-700">
          No stores exist in your organization yet. Create or assign a store before provisioning Managers.
        </p>
      )}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        {usersQuery.data?.items.length ? (
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-500">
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
                      <button
                        type="button"
                        disabled={deactivateMutation.isPending}
                        onClick={() => deactivateMutation.mutate(u.id)}
                        className="rounded-lg border border-rose-300 bg-white px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                      >
                        Deactivate
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <div className="p-6">
            <EmptyState title="No users found" description="No organization users returned." />
          </div>
        )}
      </div>
    </div>
  );
}

