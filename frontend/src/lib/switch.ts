/**
 * Admin testing tools, browser side. Both live in sessionStorage only, so they end when the tab closes.
 *  - View as: the admin keeps their own session; every request carries X-Ovelo-View-As (+ farm). The server
 *    honours it only for admins and only ever narrows access.
 *  - Log in as: a short-lived support token for one user, kept apart from the admin's own tokens, which stay
 *    untouched, so Exit is instant. It has no refresh token; when it expires we drop back to the admin.
 */
import { api } from "./api";
import type { Role } from "./types";

const VIEW_KEY = "ovelo.viewAs";
const IMP_KEY = "ovelo.support";

export interface ViewAs {
  role: Exclude<Role, "admin">;
  farm_id: number | null;
}
export interface Support {
  token: string;
  expires_at: string;
  user_name: string;
}

function read<T>(key: string): T | null {
  try {
    const v = sessionStorage.getItem(key);
    return v ? (JSON.parse(v) as T) : null;
  } catch {
    return null;
  }
}

export const switchStore = {
  viewAs: () => read<ViewAs>(VIEW_KEY),
  support: () => read<Support>(IMP_KEY),
  setViewAs: (v: ViewAs | null) => (v ? sessionStorage.setItem(VIEW_KEY, JSON.stringify(v)) : sessionStorage.removeItem(VIEW_KEY)),
  setSupport: (s: Support | null) => (s ? sessionStorage.setItem(IMP_KEY, JSON.stringify(s)) : sessionStorage.removeItem(IMP_KEY)),
};

/** Records queued offline during a switched view belong to that view only. */
function dropSwitchedQueue() {
  sessionStorage.removeItem("ovelo.syncQueue.switched");
}

/** Headers for the current mode. `own` = the admin's own identity (used to load admin-only lists while previewing). */
export function switchHeaders(own = false): { bearer?: string; headers: Record<string, string> } {
  if (own) return { headers: {} };
  const s = switchStore.support();
  if (s) return { bearer: s.token, headers: {} };
  const v = switchStore.viewAs();
  if (!v) return { headers: {} };
  const headers: Record<string, string> = { "X-Ovelo-View-As": v.role };
  if (v.farm_id) headers["X-Ovelo-View-Farm"] = String(v.farm_id);
  return { headers };
}

/** Full reload: every cached query and the farm/role-dependent layout start fresh in the new identity. */
export function reloadTo(path: string) {
  dropSwitchedQueue();
  window.location.assign(path);
}

/* ------------------------------------------------------------------ actions (call the server, then reload) */

export async function startViewAs(v: ViewAs) {
  const prev = switchStore.viewAs();
  if (prev) await api(`/admin/view-as/end?role=${prev.role}`, { method: "POST", body: {}, own: true }).catch(() => undefined);
  await api("/admin/view-as", { method: "POST", body: v, own: true }); // recorded in the audit log
  switchStore.setSupport(null);
  switchStore.setViewAs(v);
  reloadTo("/");
}

export async function exitViewAs() {
  const v = switchStore.viewAs();
  switchStore.setViewAs(null);
  try {
    await api(`/admin/view-as/end${v ? `?role=${v.role}` : ""}`, { method: "POST", body: {}, own: true });
  } finally {
    reloadTo("/admin");
  }
}

export async function startSupport(userId: number, reason: string) {
  const r = await api<{ access_token: string; expires_at: string; user: { full_name: string } }>(`/admin/impersonate/${userId}`, {
    method: "POST",
    body: { reason: reason || null },
    own: true,
  });
  switchStore.setViewAs(null);
  switchStore.setSupport({ token: r.access_token, expires_at: r.expires_at, user_name: r.user.full_name });
  reloadTo("/");
}

export async function exitSupport() {
  try {
    if (switchStore.support()) await api("/admin/impersonate-end", { method: "POST", body: {} });
  } catch {
    /* already expired */
  } finally {
    switchStore.setSupport(null);
    reloadTo("/admin");
  }
}
