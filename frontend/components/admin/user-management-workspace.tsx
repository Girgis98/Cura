"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { RefreshCw, ShieldCheck, UserCog, UserPlus, UserRoundX } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { StatusBadge } from "@/components/ui/status-badge";
import { apiRequest, isApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/presentation";
import type { PublicUser, UserListResponse, UserResponse, UserRole, UserStatus } from "@/lib/contracts/auth";

const roleOptions: Array<{ value: UserRole; label: string }> = [
  { value: "patient", label: "Patient" },
  { value: "agent", label: "Human agent" },
  { value: "review_agent", label: "Review agent" },
  { value: "moderator", label: "Moderator" },
  { value: "admin", label: "Administrator" }
];

function statusTone(status: UserStatus): "positive" | "danger" {
  return status === "active" ? "positive" : "danger";
}

export function UserManagementWorkspace() {
  const { session } = useAuth();
  const [users, setUsers] = useState<PublicUser[]>([]);
  const [roleByUserId, setRoleByUserId] = useState<Record<string, UserRole>>({});
  const [statusByUserId, setStatusByUserId] = useState<Record<string, UserStatus>>({});
  const [displayNameByUserId, setDisplayNameByUserId] = useState<Record<string, string>>({});
  const [passwordByUserId, setPasswordByUserId] = useState<Record<string, string>>({});
  const [confirmedUserId, setConfirmedUserId] = useState<string | null>(null);
  const [createConfirmed, setCreateConfirmed] = useState(false);
  const [newUser, setNewUser] = useState({
    email: "",
    displayName: "",
    password: "",
    role: "patient" as UserRole,
    status: "active" as UserStatus
  });
  const [working, setWorking] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const accessToken = session?.accessToken;

  const load = useCallback(async () => {
    if (!accessToken) return;
    const response = await apiRequest<UserListResponse>("/users", { accessToken });
    setUsers(response.items);
    setRoleByUserId(Object.fromEntries(response.items.map((user) => [user.id, user.role])));
    setStatusByUserId(Object.fromEntries(response.items.map((user) => [user.id, user.status])));
    setDisplayNameByUserId(Object.fromEntries(response.items.map((user) => [user.id, user.display_name])));
    setPasswordByUserId({});
  }, [accessToken]);

  useEffect(() => {
    void load().catch((requestError: unknown) => {
      setError(isApiError(requestError) ? requestError.message : "Unable to load users.");
    });
  }, [load]);

  const activeAdmins = useMemo(
    () => users.filter((user) => user.role === "admin" && user.status === "active").length,
    [users]
  );

  async function saveUser(user: PublicUser) {
    if (!accessToken) return;
    const role = roleByUserId[user.id] ?? user.role;
    const status = statusByUserId[user.id] ?? user.status;
    const displayName = displayNameByUserId[user.id] ?? user.display_name;
    const password = passwordByUserId[user.id]?.trim() ?? "";
    const accessChanged = role !== user.role || status !== user.status;
    const profileChanged = displayName !== user.display_name || password.length > 0;
    if (user.id === session?.user.id && accessChanged) {
      setError("You may update your name or password, but not your own role or account status.");
      return;
    }
    if (!accessChanged && !profileChanged) {
      setError("Choose an account change before saving.");
      return;
    }
    if (confirmedUserId !== user.id) {
      setError("Confirm the change before saving this user's access.");
      return;
    }
    setWorking(user.id);
    setError(null);
    setNotice(null);
    try {
      const payload: Record<string, string> = { confirmation: "CONFIRM" };
      if (profileChanged) {
        payload.display_name = displayName;
        if (password) payload.password = password;
      }
      if (user.id !== session?.user.id) {
        payload.role = role;
        payload.status = status;
      }
      const response = await apiRequest<UserResponse>(`/users/${user.id}`, {
        method: "PATCH",
        accessToken,
        json: payload
      });
      setUsers((current) => current.map((item) => (item.id === user.id ? response.user : item)));
      setRoleByUserId((current) => ({ ...current, [user.id]: response.user.role }));
      setStatusByUserId((current) => ({ ...current, [user.id]: response.user.status }));
      setDisplayNameByUserId((current) => ({ ...current, [user.id]: response.user.display_name }));
      setPasswordByUserId((current) => ({ ...current, [user.id]: "" }));
      setConfirmedUserId(null);
      setNotice(`${response.user.display_name}'s access was updated and is now enforced on their next request.`);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to update this user.");
    } finally {
      setWorking(null);
    }
  }

  async function createNewUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken || !createConfirmed) return;
    setWorking("create");
    setError(null);
    setNotice(null);
    try {
      const response = await apiRequest<UserResponse>("/users", {
        method: "POST",
        accessToken,
        json: {
          email: newUser.email.trim(),
          display_name: newUser.displayName.trim(),
          password: newUser.password,
          role: newUser.role,
          status: newUser.status,
          confirmation: "CONFIRM"
        }
      });
      setUsers((current) => [...current, response.user].sort((a, b) => a.email.localeCompare(b.email)));
      setRoleByUserId((current) => ({ ...current, [response.user.id]: response.user.role }));
      setStatusByUserId((current) => ({ ...current, [response.user.id]: response.user.status }));
      setDisplayNameByUserId((current) => ({ ...current, [response.user.id]: response.user.display_name }));
      setNewUser({ email: "", displayName: "", password: "", role: "patient", status: "active" });
      setCreateConfirmed(false);
      setNotice(`${response.user.display_name} was added. Their email is fixed and cannot be edited here.`);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to create this user.");
    } finally {
      setWorking(null);
    }
  }

  async function removeUser(user: PublicUser) {
    if (!accessToken || user.id === session?.user.id || user.status === "disabled") return;
    if (confirmedUserId !== user.id) {
      setError("Confirm the removal before removing this user's access.");
      return;
    }
    setWorking(`remove-${user.id}`);
    setError(null);
    setNotice(null);
    try {
      const response = await apiRequest<UserResponse>(`/users/${user.id}`, {
        method: "DELETE",
        accessToken,
        json: { confirmation: "CONFIRM" }
      });
      setUsers((current) => current.map((item) => (item.id === user.id ? response.user : item)));
      setStatusByUserId((current) => ({ ...current, [user.id]: response.user.status }));
      setConfirmedUserId(null);
      setNotice(`${response.user.display_name}'s access was removed. The account is retained for audit history.`);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to remove this user.");
    } finally {
      setWorking(null);
    }
  }

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="cura-eyebrow">Administration</p>
          <h1 className="cura-title mt-2">Users and roles</h1>
          <p className="cura-lede mt-3">
            Create accounts, edit names, passwords, roles, and status, or remove access when necessary. Email is immutable. Provider administration remains administrator-only; review agents cannot be granted provider access through this screen.
          </p>
        </div>
        <Button variant="secondary" onClick={() => void load()} disabled={working !== null}>
          <RefreshCw className="mr-2 h-4 w-4" aria-hidden="true" /> Refresh
        </Button>
      </section>
      <p className="rounded-lg border border-line/20 bg-mist px-4 py-3 text-sm text-ink-muted">
        <ShieldCheck className="mr-2 inline h-4 w-4 text-teal" aria-hidden="true" />
        {activeAdmins} active administrator{activeAdmins === 1 ? "" : "s"}. You cannot change your own access here, and the backend protects the final active administrator.
      </p>
      {error ? <p role="alert" className="cura-alert-danger p-4 text-sm">{error}</p> : null}
      {notice ? <p role="status" className="cura-alert-success p-4 text-sm">{notice}</p> : null}
      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <UserPlus className="h-4 w-4 text-teal" aria-hidden="true" />
            <div>
              <p className="cura-eyebrow">Add account</p>
              <h2 className="text-lg font-bold">Create a user with a fixed email</h2>
            </div>
          </div>
          <p className="mt-2 text-sm text-ink-muted">Choose the user type and initial access. Email is set once and is never editable.</p>
        </CardHeader>
        <CardContent>
          <form className="grid gap-3 md:grid-cols-2 xl:grid-cols-5" onSubmit={(event) => void createNewUser(event)}>
            <label className="grid gap-1 text-sm font-medium text-ink">Email<input className="cura-field" type="email" value={newUser.email} onChange={(event) => setNewUser((current) => ({ ...current, email: event.target.value }))} required /></label>
            <label className="grid gap-1 text-sm font-medium text-ink">Name<input className="cura-field" value={newUser.displayName} onChange={(event) => setNewUser((current) => ({ ...current, displayName: event.target.value }))} maxLength={120} required /></label>
            <label className="grid gap-1 text-sm font-medium text-ink">Temporary password<input className="cura-field" type="password" value={newUser.password} onChange={(event) => setNewUser((current) => ({ ...current, password: event.target.value }))} minLength={8} required /></label>
            <label className="grid gap-1 text-sm font-medium text-ink">User type<select className="cura-field" value={newUser.role} onChange={(event) => setNewUser((current) => ({ ...current, role: event.target.value as UserRole }))}>{roleOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>
            <label className="grid gap-1 text-sm font-medium text-ink">Initial status<select className="cura-field" value={newUser.status} onChange={(event) => setNewUser((current) => ({ ...current, status: event.target.value as UserStatus }))}><option value="active">Active</option><option value="disabled">Disabled</option></select></label>
            <div className="flex flex-wrap items-center gap-3 md:col-span-2 xl:col-span-5">
              <label className="flex items-start gap-2 text-sm text-ink-muted"><input type="checkbox" checked={createConfirmed} onChange={(event) => setCreateConfirmed(event.target.checked)} disabled={working !== null} />I understand the account will be created with this fixed email and selected access.</label>
              <Button type="submit" size="small" disabled={working !== null || !createConfirmed}>{working === "create" ? "Creating…" : "Add user"}</Button>
            </div>
          </form>
        </CardContent>
      </Card>
      <div className="grid gap-4 xl:grid-cols-2">
        {users.map((user) => {
          const isSelf = user.id === session?.user.id;
          const selectedRole = roleByUserId[user.id] ?? user.role;
          const selectedStatus = statusByUserId[user.id] ?? user.status;
          const selectedDisplayName = displayNameByUserId[user.id] ?? user.display_name;
          const password = passwordByUserId[user.id] ?? "";
          const accessChanged = selectedRole !== user.role || selectedStatus !== user.status;
          const profileChanged = selectedDisplayName !== user.display_name || password.length > 0;
          const changed = accessChanged || profileChanged;
          return (
            <Card key={user.id} data-testid={`user-card-${user.id}`}>
              <CardHeader className="flex-row items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <UserCog className="h-4 w-4 text-teal" aria-hidden="true" />
                    <h2 className="font-semibold text-ink">{user.display_name}</h2>
                  </div>
                  <p className="mt-1 text-sm text-ink-muted">{user.email}</p>
                </div>
                <StatusBadge tone={statusTone(user.status)}>{user.status}</StatusBadge>
              </CardHeader>
              <CardContent className="space-y-3">
                <p className="text-xs text-ink-soft">Created {formatDateTime(user.created_at)}</p>
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="grid gap-1 text-sm font-medium text-ink">Name<input className="cura-field" value={selectedDisplayName} onChange={(event) => setDisplayNameByUserId((current) => ({ ...current, [user.id]: event.target.value }))} maxLength={120} disabled={working !== null} /></label>
                  <label className="grid gap-1 text-sm font-medium text-ink">New password<input className="cura-field" type="password" placeholder="Leave blank to keep current" value={password} onChange={(event) => setPasswordByUserId((current) => ({ ...current, [user.id]: event.target.value }))} minLength={8} disabled={working !== null} /></label>
                </div>
                {isSelf ? <p className="rounded-md border border-line/20 bg-mist px-3 py-2 text-sm text-ink-muted">Your own role and status are protected; you can update only your name and password.</p> : (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="grid gap-3 sm:grid-cols-2">
                      <label className="grid gap-1 text-sm font-medium text-ink">
                        Role
                        <select
                          className="cura-field"
                          value={selectedRole}
                          onChange={(event) => setRoleByUserId((current) => ({
                            ...current,
                            [user.id]: event.target.value as UserRole
                          }))}
                          disabled={working !== null}
                        >
                          {roleOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                        </select>
                      </label>
                      <label className="grid gap-1 text-sm font-medium text-ink">
                        Account status
                        <select
                          className="cura-field"
                          value={selectedStatus}
                          onChange={(event) => setStatusByUserId((current) => ({
                            ...current,
                            [user.id]: event.target.value as UserStatus
                          }))}
                          disabled={working !== null}
                        >
                          <option value="active">Active</option>
                          <option value="disabled">Disabled</option>
                        </select>
                      </label>
                    </div>
                  </div>
                )}
                {changed || (!isSelf && user.status === "active") ? (
                  <label className="flex cursor-pointer items-start gap-2 text-sm text-ink-muted">
                    <input
                      type="checkbox"
                      checked={confirmedUserId === user.id}
                      onChange={(event) => setConfirmedUserId(event.target.checked ? user.id : null)}
                      disabled={working !== null}
                    />
                    {changed ? "I understand these account changes take effect on the user&apos;s next request." : "I understand removing access disables this account and retains its history."}
                  </label>
                ) : null}
                <Button
                  size="small"
                  onClick={() => void saveUser(user)}
                  disabled={working !== null || !changed || confirmedUserId !== user.id}
                >
                  {working === user.id ? "Saving…" : "Save access"}
                </Button>
                {!isSelf ? <Button type="button" size="small" variant="ghost" onClick={() => void removeUser(user)} disabled={working !== null || confirmedUserId !== user.id || user.status === "disabled"}>
                  <UserRoundX className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />{working === `remove-${user.id}` ? "Removing…" : "Remove access"}
                </Button> : null}
              </CardContent>
            </Card>
          );
        })}
      </div>
      {users.length === 0 ? <p className="text-sm text-ink-muted">No users are available.</p> : null}
    </div>
  );
}
