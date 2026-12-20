import { Link } from "react-router-dom";
import { ChevronRight, type LucideIcon } from "lucide-react";
import { useT } from "../i18n";

export interface QuickAction {
  key: string;
  label: string;
  hint?: string;
  icon: LucideIcon;
  /** a route of an existing page, or an in-page action (e.g. scroll to a card) */
  to?: string;
  onClick?: () => void;
  primary?: boolean;
}

/** Compact row of shortcuts to existing pages/workflows. The caller decides which actions the user is allowed to see. */
export function QuickActions({ actions }: { actions: QuickAction[] }) {
  const t = useT();
  if (!actions.length) return null;
  return (
    <section className="qa-section dash-section" aria-labelledby="qa-h">
      <h2 id="qa-h" className="sr-only">{t("qa.title")}</h2>
      <ul className="qa-list">
        {actions.map((a) => {
          const I = a.icon;
          const inner = (
            <>
              <span className="qa-icon" aria-hidden><I size={18} strokeWidth={1.9} /></span>
              <span className="qa-text">
                <strong>{a.label}</strong>
                {a.hint && <small>{a.hint}</small>}
              </span>
              <ChevronRight className="qa-go" size={16} strokeWidth={1.9} aria-hidden />
            </>
          );
          const cls = `qa-item${a.primary ? " is-primary" : ""}`;
          return (
            <li key={a.key}>
              {a.to ? (
                <Link to={a.to} className={cls}>{inner}</Link>
              ) : (
                <button type="button" className={cls} onClick={a.onClick}>{inner}</button>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Scrolls to a card on the same page and moves keyboard focus to its first control. */
export function scrollToCard(id: string) {
  const el = document.getElementById(id);
  if (!el) return;
  el.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  const focusable = el.querySelector<HTMLElement>("button, a, select, input");
  window.setTimeout(() => focusable?.focus({ preventScroll: true }), 350);
}
