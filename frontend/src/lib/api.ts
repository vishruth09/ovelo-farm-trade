/** Thin fetch wrapper for the FastAPI backend: bearer tokens, one transparent refresh, typed errors. */
import { switchHeaders, switchStore } from "./switch";

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) || "/api/v1";
const ACCESS = "ovelo.access";
const REFRESH = "ovelo.refresh";

export class ApiError extends Error {
  status: number;
  code?: string;
  fields?: Record<string, string>;
  constructor(status: number, message: string, code?: string, fields?: Record<string, string>) {
    super(message);
    this.status = status;
    this.code = code;
    this.fields = fields;
  }
}

/**
 * Token storage. "Remember me" keeps tokens in localStorage (survives closing the browser); otherwise they live in
 * sessionStorage and are gone when the browser/tab closes. Only server-issued tokens are stored, never passwords.
 */
function tokenStore(): Storage {
  return sessionStorage.getItem(REFRESH) ? sessionStorage : localStorage;
}

export const tokens = {
  get access() {
    return tokenStore().getItem(ACCESS);
  },
  get refresh() {
    return tokenStore().getItem(REFRESH);
  },
  /** persist: true = remember on this device, false = this browser session only, undefined = keep current choice. */
  set(access: string, refresh: string, persist?: boolean) {
    const store = persist === undefined ? tokenStore() : persist ? localStorage : sessionStorage;
    const other = store === localStorage ? sessionStorage : localStorage;
    other.removeItem(ACCESS);
    other.removeItem(REFRESH);
    store.setItem(ACCESS, access);
    store.setItem(REFRESH, refresh);
  },
  clear() {
    for (const s of [localStorage, sessionStorage]) {
      s.removeItem(ACCESS);
      s.removeItem(REFRESH);
    }
  },
};

let refreshing: Promise<boolean> | null = null;
let onAuthLost: () => void = () => {};
export function setAuthLostHandler(fn: () => void) {
  onAuthLost = fn;
}

async function refreshTokens(): Promise<boolean> {
  const rt = tokens.refresh;
  if (!rt) return false;
  if (!refreshing) {
    refreshing = fetch(`${BASE}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: rt }),
    })
      .then(async (r) => {
        if (!r.ok) return false;
        const data = await r.json();
        tokens.set(data.access_token, data.refresh_token);
        return true;
      })
      .catch(() => false)
      .finally(() => {
        setTimeout(() => (refreshing = null), 0);
      });
  }
  return refreshing;
}

function toError(status: number, body: unknown): ApiError {
  const b = body as { detail?: unknown; code?: string } | null;
  if (b && Array.isArray(b.detail)) {
    // FastAPI validation errors -> field map + readable message
    const fields: Record<string, string> = {};
    for (const d of b.detail as { loc: (string | number)[]; msg: string }[]) {
      const key = String(d.loc[d.loc.length - 1]);
      fields[key] = d.msg.replace(/^Value error, /, "");
    }
    const msg = Object.entries(fields)
      .map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`)
      .join("; ");
    return new ApiError(status, msg || "Please check the form", "validation", fields);
  }
  const detail = b && typeof b.detail === "string" ? b.detail : status >= 500 ? "Server error. Please try again." : "Request failed";
  return new ApiError(status, detail, b?.code);
}

/** own: send the admin's own identity even while viewing as a role (admin-only lists in the switcher). */
type Opts = { method?: string; body?: unknown; headers?: Record<string, string>; form?: FormData; auth?: boolean; own?: boolean };

export async function api<T = unknown>(path: string, opts: Opts = {}, retried = false): Promise<T> {
  const sw = switchHeaders(opts.own);
  const headers: Record<string, string> = { Accept: "application/json", ...(opts.auth !== false ? sw.headers : {}), ...(opts.headers || {}) };
  const bearer = sw.bearer || tokens.access;
  if (opts.auth !== false && bearer) headers.Authorization = `Bearer ${bearer}`;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { method: opts.method || (body ? "POST" : "GET"), headers, body });
  } catch {
    throw new ApiError(0, "No connection. Check your internet and try again.", "offline");
  }
  if (res.status === 401 && opts.auth !== false && sw.bearer) {
    // the support session expired or was ended: back to the admin's own session
    switchStore.setSupport(null);
    window.location.assign("/admin?ended=support");
    throw new ApiError(401, "Support session ended");
  }
  if (res.status === 401 && opts.auth !== false && !retried && tokens.refresh) {
    if (await refreshTokens()) return api<T>(path, opts, true);
    tokens.clear();
    onAuthLost();
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) throw toError(res.status, data);
  return data as T;
}

export const get = <T = unknown>(path: string) => api<T>(path);
export const post = <T = unknown>(path: string, body?: unknown, headers?: Record<string, string>) =>
  api<T>(path, { method: "POST", body: body ?? {}, headers });
export const put = <T = unknown>(path: string, body: unknown) => api<T>(path, { method: "PUT", body });
export const patch = <T = unknown>(path: string, body: unknown) => api<T>(path, { method: "PATCH", body });
export const del = <T = unknown>(path: string) => api<T>(path, { method: "DELETE" });

/** Build a query string, skipping empty values. */
export function qs(params: Record<string, string | number | boolean | null | undefined>) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export function newId(): string {
  return crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

/** Authenticated file download/view (documents are access-controlled, so <img src> cannot be used directly). */
export async function fetchBlobUrl(path: string): Promise<string> {
  const sw = switchHeaders();
  const bearer = sw.bearer || tokens.access;
  const res = await fetch(`${BASE}${path}`, { headers: { ...sw.headers, ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}) } });
  if (!res.ok) throw new ApiError(res.status, "Could not load file");
  return URL.createObjectURL(await res.blob());
}
