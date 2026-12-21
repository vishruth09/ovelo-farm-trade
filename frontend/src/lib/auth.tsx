import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, post, setAuthLostHandler, tokens } from "./api";
import { exitSupport, exitViewAs, switchStore } from "./switch";
import type { Role, User } from "./types";

interface TokenOut {
  access_token: string;
  refresh_token: string;
  user: User;
}

interface AuthState {
  user: User | null;
  loading: boolean;
  login: (identifier: string, password: string, remember?: boolean) => Promise<User>;
  register: (body: { full_name: string; email?: string; phone?: string; password: string; roles: Role[] }) => Promise<User>;
  /** Sign in/up with a Google ID token. Rejects with ApiError code "registration_required" for a new Google account without roles. */
  googleSignIn: (credential: string, roles?: Role[], remember?: boolean) => Promise<User>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
  hasRole: (...r: Role[]) => boolean;
}

const Ctx = createContext<AuthState | null>(null);

function deviceName() {
  const ua = navigator.userAgent;
  const os = /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : /Windows/.test(ua) ? "Windows" : /Mac/.test(ua) ? "Mac" : "Web";
  return `${os} browser`;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const qc = useQueryClient();

  const refreshUser = useCallback(async () => {
    if (!tokens.access) {
      setUser(null);
      return;
    }
    try {
      setUser(await api<User>("/auth/me"));
    } catch {
      setUser(null);
    }
  }, []);

  useEffect(() => {
    setAuthLostHandler(() => {
      setUser(null);
      qc.clear();
    });
    refreshUser().finally(() => setLoading(false));
  }, [refreshUser, qc]);

  const accept = (d: TokenOut, remember = true) => {
    tokens.set(d.access_token, d.refresh_token, remember);
    setUser(d.user);
    return d.user;
  };

  const login = useCallback(async (identifier: string, password: string, remember = true) => {
    const d = await api<TokenOut>("/auth/login", { method: "POST", body: { identifier, password, device_name: deviceName() }, auth: false });
    qc.clear();
    return accept(d, remember);
  }, [qc]);

  const register = useCallback(async (body: Parameters<AuthState["register"]>[0]) => {
    const d = await api<TokenOut>("/auth/register", { method: "POST", body: { ...body, device_name: deviceName() }, auth: false });
    qc.clear();
    return accept(d);
  }, [qc]);

  const googleSignIn = useCallback(async (credential: string, roles?: Role[], remember = true) => {
    const d = await api<TokenOut>("/auth/google", { method: "POST", body: { credential, roles: roles?.length ? roles : null, device_name: deviceName() }, auth: false });
    qc.clear();
    return accept(d, remember);
  }, [qc]);

  const logout = useCallback(async () => {
    // Signing out while switched only leaves the switched view; the admin stays signed in.
    if (switchStore.support()) return exitSupport();
    if (switchStore.viewAs()) return exitViewAs();
    try {
      if (tokens.refresh) await post("/auth/logout", { refresh_token: tokens.refresh });
    } catch {
      /* already logged out server-side */
    }
    tokens.clear();
    setUser(null);
    qc.clear();
  }, [qc]);

  const hasRole = useCallback((...r: Role[]) => !!user && r.some((x) => user.roles.includes(x)), [user]);

  const value = useMemo(
    () => ({ user, loading, login, register, googleSignIn, logout, refreshUser, hasRole }),
    [user, loading, login, register, googleSignIn, logout, refreshUser, hasRole],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth outside AuthProvider");
  return c;
}

/** True for users who work on farms (any farm membership role or owner). */
export function isFarmUser(u: User | null) {
  return !!u && u.roles.some((r) => ["farm_owner", "farm_manager", "worker", "veterinarian"].includes(r));
}
