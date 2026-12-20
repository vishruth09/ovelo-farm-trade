import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Bell, ChevronDown, LogOut, Repeat2, Settings, UserRound, type LucideIcon } from "lucide-react";
import { useT } from "../i18n";
import { get } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useFarm } from "../lib/farm";
import { useSyncQueue } from "../lib/offline";
import { RoleBadge, useRole } from "./RoleBadge";

/** First and last initial, e.g. "Shilpa Reddy" → "SR". */
export function initials(name?: string | null) {
  const parts = (name || "").trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] || "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase() || "?";
}

/** True below 640px, where the menu opens as a bottom sheet. */
function useIsPhone() {
  const q = "(max-width: 639px)";
  const [phone, setPhone] = useState(() => typeof window !== "undefined" && !!window.matchMedia?.(q).matches);
  useEffect(() => {
    const m = window.matchMedia?.(q);
    if (!m) return;
    const on = () => setPhone(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return phone;
}

interface Item {
  key: string;
  icon: LucideIcon;
  label: string;
  onSelect: () => void;
  badge?: number;
  danger?: boolean;
}

/**
 * Account menu opened from the avatar in the top bar: who you are, where you are working, and account actions.
 * Keyboard: Enter/Space/ArrowDown open it, arrows/Home/End move, Esc closes and returns focus to the avatar.
 * Below 640px it opens as a bottom sheet (CSS).
 */
export function AccountMenu() {
  const t = useT();
  const { user, logout } = useAuth();
  const { farms } = useFarm();
  const role = useRole();
  const nav = useNavigate();
  const loc = useLocation();
  const queue = useSyncQueue();
  const unsent = queue.filter((q) => q.status !== "synced").length;
  const { data: unread } = useQuery({
    queryKey: ["unread"],
    queryFn: () => get<{ count: number }>("/notifications/unread-count"),
    refetchInterval: 60_000,
    enabled: !!user,
  });
  const [open, setOpen] = useState(false);
  const [confirmLogout, setConfirmLogout] = useState(false);
  const focusOnOpen = useRef<"first" | "last">("first");
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const phone = useIsPhone();
  const menuId = useId();
  const triggerId = useId();

  const close = useCallback((returnFocus = true) => {
    setOpen(false);
    setConfirmLogout(false);
    if (returnFocus) triggerRef.current?.focus();
  }, []);

  // close when the page changes
  useEffect(() => {
    setOpen(false);
    setConfirmLogout(false);
  }, [loc.pathname, loc.search]);

  // outside click closes (focus goes where the person clicked)
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const n = e.target as Node;
      if (!panelRef.current?.contains(n) && !triggerRef.current?.contains(n)) close(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open, close]);

  // move focus into the menu when it opens or switches to the log-out confirmation
  useEffect(() => {
    if (!open) return;
    const id = requestAnimationFrame(() => {
      const items = menuItems();
      const target = confirmLogout ? panelRef.current?.querySelector<HTMLElement>("[data-confirm-stay]") : focusOnOpen.current === "last" ? items[items.length - 1] : items[0];
      target?.focus();
    });
    return () => cancelAnimationFrame(id);
  }, [open, confirmLogout]);

  if (!user) return null;

  const first = (user.full_name || "").trim().split(/\s+/)[0] || "";
  const contact = user.email || user.phone || "";
  const go = (to: string) => {
    close(false);
    nav(to);
  };
  const askLogout = () => {
    if (unsent > 0) setConfirmLogout(true);
    else {
      close(false);
      void logout();
    }
  };

  const groups: Item[][] = [
    [
      ...(farms.length > 1 ? [{ key: "switch", icon: Repeat2, label: t("acct.switchFarm"), onSelect: () => go("/farms") }] : []),
      { key: "profile", icon: UserRound, label: t("acct.profile"), onSelect: () => go("/profile") },
      { key: "settings", icon: Settings, label: t("acct.settings"), onSelect: () => go("/profile?tab=security") },
      { key: "notifications", icon: Bell, label: t("nav.notifications"), onSelect: () => go("/notifications"), badge: unread?.count || 0 },
    ],
    [{ key: "logout", icon: LogOut, label: t("auth.logout"), onSelect: askLogout, danger: true }],
  ];

  function menuItems() {
    return Array.from(panelRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);
  }

  const onPanelKey = (e: ReactKeyboardEvent) => {
    const items = menuItems();
    const i = items.indexOf(document.activeElement as HTMLElement);
    if (e.key === "Escape") {
      e.preventDefault();
      close(true);
    } else if (e.key === "Tab") {
      close(false);
    } else if (!items.length) {
      return;
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      items[(i + 1) % items.length].focus();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      items[(i - 1 + items.length) % items.length].focus();
    } else if (e.key === "Home") {
      e.preventDefault();
      items[0].focus();
    } else if (e.key === "End") {
      e.preventDefault();
      items[items.length - 1].focus();
    }
  };

  const onTriggerKey = (e: ReactKeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      focusOnOpen.current = e.key === "ArrowUp" ? "last" : "first";
      setOpen(true);
    }
  };

  return (
    <div className={`acct${open ? " is-open" : ""}`}>
      <button
        ref={triggerRef}
        id={triggerId}
        type="button"
        className="avatar-btn"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={t("nav.userMenuFor", { name: user.full_name, role: role.label })}
        title={t("nav.userMenu")}
        onClick={() => {
          focusOnOpen.current = "first";
          if (open) close(false);
          else setOpen(true);
        }}
        onKeyDown={onTriggerKey}
      >
        <span className="avatar" aria-hidden>{initials(user.full_name)}</span>
        <span className="avatar-name" aria-hidden>{first}</span>
        <ChevronDown size={16} strokeWidth={1.75} className="avatar-caret" aria-hidden />
      </button>
      {open && portalOnPhone(
        <>
          <div className="acct-backdrop" aria-hidden onClick={() => close(false)} />
          <div ref={panelRef} id={menuId} className="acct-pop" role="menu" aria-labelledby={triggerId} onKeyDown={onPanelKey}>
            <span className="acct-grab" aria-hidden />
            <div className="acct-head" role="presentation">
              <span className="acct-avatar" aria-hidden>{initials(user.full_name)}</span>
              <div className="acct-id">
                <strong className="acct-name">{user.full_name}</strong>
                {contact && <span className="acct-email" title={contact}>{contact}</span>}
                <span className="acct-where">
                  <RoleBadge compact />
                  {role.farmName && (
                    <>
                      <span className="acct-dot" aria-hidden>·</span>
                      <span className="acct-farm" title={role.farmName}>{role.farmName}</span>
                    </>
                  )}
                </span>
              </div>
            </div>
            {confirmLogout ? (
              <div className="acct-confirm" role="group" aria-labelledby={`${menuId}-confirm`}>
                <p id={`${menuId}-confirm`}>{t("acct.unsentWarn", { n: unsent })}</p>
                <div className="acct-confirm-actions">
                  <button type="button" className="btn btn-outline btn-sm" data-confirm-stay onClick={() => setConfirmLogout(false)}>{t("acct.stay")}</button>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    onClick={() => {
                      close(false);
                      void logout();
                    }}
                  >
                    {t("acct.logoutAnyway")}
                  </button>
                </div>
              </div>
            ) : (
              groups.map((g, gi) => (
                <div key={gi} className="acct-group" role="group">
                  {g.map((it) => {
                    const I = it.icon;
                    return (
                      <button key={it.key} type="button" role="menuitem" tabIndex={-1} className={`acct-item${it.danger ? " is-danger" : ""}`} onClick={it.onSelect}>
                        <I size={16} strokeWidth={1.9} aria-hidden />
                        <span className="acct-label">{it.label}</span>
                        {it.badge ? (
                          <span className="acct-badge" aria-label={t("acct.unread", { n: it.badge })}>
                            {it.badge > 99 ? "99+" : it.badge}
                          </span>
                        ) : null}
                      </button>
                    );
                  })}
                </div>
              ))
            )}
          </div>
        </>,
      )}
    </div>
  );

  // The top bar's blur creates its own layer, which would pin a fixed bottom sheet inside it; on phones render on <body>.
  function portalOnPhone(node: ReactNode) {
    return phone ? createPortal(<div className="acct acct-sheet is-open">{node}</div>, document.body) : node;
  }
}
