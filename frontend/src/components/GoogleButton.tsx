/**
 * "Sign in with Google" using Google Identity Services. The client ID comes from the backend
 * (GET /auth/providers) so it is configured in one place (backend .env GOOGLE_CLIENT_ID).
 * Google returns a signed ID token ("credential"); the backend verifies it, never the browser.
 */
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useT } from "../i18n";
import { api } from "../lib/api";

interface GoogleId {
  initialize: (o: { client_id: string; callback: (r: { credential: string }) => void; ux_mode?: string; context?: string }) => void;
  renderButton: (el: HTMLElement, o: Record<string, unknown>) => void;
}
declare global {
  interface Window {
    google?: { accounts: { id: GoogleId } };
  }
}

let scriptPromise: Promise<void> | null = null;
function loadGoogleScript(): Promise<void> {
  if (window.google?.accounts?.id) return Promise.resolve();
  scriptPromise ??= new Promise<void>((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "https://accounts.google.com/gsi/client";
    s.async = true;
    s.onload = () => resolve();
    s.onerror = () => {
      scriptPromise = null;
      reject(new Error("Google sign-in could not load. Check your internet connection."));
    };
    document.head.appendChild(s);
  });
  return scriptPromise;
}

export function useGoogleConfig() {
  return useQuery({
    queryKey: ["auth-providers"],
    queryFn: () => api<{ google_client_id: string | null }>("/auth/providers", { auth: false }),
    staleTime: 5 * 60_000,
  });
}

export function GoogleButton({ mode, onCredential }: { mode: "signin" | "signup"; onCredential: (credential: string) => void }) {
  const t = useT();
  const { data } = useGoogleConfig();
  const holder = useRef<HTMLDivElement>(null);
  const callback = useRef(onCredential);
  callback.current = onCredential;
  const [loadError, setLoadError] = useState<string | null>(null);
  const [note, setNote] = useState(false);
  const clientId = data?.google_client_id;

  useEffect(() => {
    if (!clientId || !holder.current) return;
    let cancelled = false;
    loadGoogleScript()
      .then(() => {
        if (cancelled || !holder.current || !window.google) return;
        window.google.accounts.id.initialize({
          client_id: clientId,
          callback: (r) => callback.current(r.credential),
          ux_mode: "popup",
          context: mode === "signup" ? "signup" : "signin",
        });
        holder.current.innerHTML = "";
        window.google.accounts.id.renderButton(holder.current, {
          type: "standard",
          theme: "outline",
          size: "large",
          shape: "rectangular",
          text: mode === "signup" ? "signup_with" : "continue_with",
          logo_alignment: "center",
          width: Math.min(400, Math.max(200, holder.current.offsetWidth || 300)), // Google caps its button at 400px
        });
      })
      .catch((e: Error) => !cancelled && setLoadError(e.message));
    return () => {
      cancelled = true;
    };
  }, [clientId, mode]);

  if (clientId) {
    return (
      <div className="google-wrap">
        <div ref={holder} className="google-holder" />
        {loadError && <small className="field-error">{loadError}</small>}
      </div>
    );
  }
  // Not configured on the server: keep the layout, explain instead of failing silently.
  return (
    <div className="google-wrap">
      <button type="button" className="social-btn" onClick={() => setNote(true)} aria-describedby={note ? "google-note" : undefined}>
        <GoogleLogo /> {t("auth.google")}
      </button>
      {note && (
        <small id="google-note" className="muted" role="status">
          {t("auth.googleNotSetUp")}
        </small>
      )}
    </div>
  );
}

function GoogleLogo() {
  return (
    <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
      <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.9 1.2 8 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" />
      <path fill="#FF3D00" d="M6.3 14.7l6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.9 1.2 8 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
      <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z" />
      <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" />
    </svg>
  );
}
