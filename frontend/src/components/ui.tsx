import { useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { Link } from "react-router-dom";
import { useEnumLabel, useT } from "../i18n";
import { ApiError } from "../lib/api";
import type { LucideIcon } from "lucide-react";
import { X } from "lucide-react";
import { Icon } from "./Icon";

export function Button({
  variant = "primary",
  size,
  loading,
  children,
  className = "",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "accent" | "outline" | "ghost" | "danger" | "success"; size?: "sm" | "lg" | "xl"; loading?: boolean }) {
  return (
    <button
      className={`btn btn-${variant} ${size ? `btn-${size}` : ""} ${className}`}
      disabled={loading || rest.disabled}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading ? <span className="spinner" aria-hidden /> : null}
      {children}
    </button>
  );
}

export function LinkButton({ to, children, variant = "primary", size }: { to: string; children: ReactNode; variant?: string; size?: string }) {
  return (
    <Link to={to} className={`btn btn-${variant} ${size ? `btn-${size}` : ""}`}>
      {children}
    </Link>
  );
}

export function Card({ title, subtitle, actions, children, className = "", tag }: { title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; tag?: ReactNode }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <header className="card-head">
          <div className="card-title">
            <h2>
              {title} {tag}
            </h2>
            {subtitle && <p className="card-sub">{subtitle}</p>}
          </div>
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </div>
  );
}

export function Stat({ label, value, hint, tone, to, icon }: { label: ReactNode; value: ReactNode; hint?: ReactNode; tone?: "good" | "warn" | "bad"; to?: string; icon?: LucideIcon }) {
  const I = icon;
  const body = (
    <>
      {I ? (
        <span className="stat-top">
          <span className="stat-label">{label}</span>
          <span className="stat-icon" aria-hidden><I size={18} strokeWidth={1.75} /></span>
        </span>
      ) : (
        <span className="stat-label">{label}</span>
      )}
      <span className={`stat-value ${tone ? `tone-${tone}` : ""} ${typeof value === "string" && /[a-z]{3,}/i.test(value) && !/^[₹\d]/.test(value) ? "is-text" : ""}`}>{value}</span>
      {hint && <span className="stat-hint">{hint}</span>}
    </>
  );
  return to ? (
    <Link to={to} className="stat stat-link">
      {body}
    </Link>
  ) : (
    <div className="stat">{body}</div>
  );
}

/** KPI card with a label, big value, optional hint and a muted line icon. */
export const StatCard = Stat;

/** Greyed placeholder KPI card for empty states (no fake numbers). */
export function SkeletonStat({ label, icon: I }: { label: ReactNode; icon?: LucideIcon }) {
  return (
    <div className="stat skeleton" aria-hidden>
      <span className="stat-top">
        <span className="stat-label">{label}</span>
        {I && <span className="stat-icon"><I size={18} strokeWidth={1.75} /></span>}
      </span>
      <span className="skel-bar" />
      <span className="skel-bar short" />
    </div>
  );
}

/** Smoothly expands/collapses its children (height animates; respects reduced motion). */
export function Collapse({ open, children, id }: { open: boolean; children: ReactNode; id?: string }) {
  return (
    <div id={id} className={`collapse${open ? " open" : ""}`} inert={!open}>
      <div className="collapse-inner">{children}</div>
    </div>
  );
}

/** Data provenance tag: Actual / Estimated / Forecast / Scenario / AI interpretation are never mixed silently. */
export function DataTag({ kind }: { kind: "actual" | "observed" | "estimated" | "forecast" | "scenario" | "ai_interpretation" | string }) {
  const t = useT();
  const k = kind === "observed" ? "actual" : kind;
  const tip = t(`dataTip.${k}`);
  return <span className={`datatag datatag-${k}`} title={tip.startsWith("dataTip.") ? undefined : tip}>{t(`data.${k}`)}</span>;
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: string }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function PriorityBadge({ p }: { p: string }) {
  const t = useT();
  return <span className={`badge prio-${p}`}>{t(`priority.${p}`)}</span>;
}

export function StatusBadge({ s }: { s: string }) {
  const label = useEnumLabel();
  const tone =
    {
      active: "good", completed: "good", COMPLETED: "good", verified: "good", paid: "good", succeeded: "good", resolved: "good", approved: "good", synced: "good", online: "good", working: "good", present: "good",
      pending: "warn", in_progress: "warn", PLACED: "warn", open: "warn", planned: "warn", under_review: "warn", draft: "warn", unpaid: "warn", created: "warn",
      failed: "bad", rejected: "bad", cancelled: "bad", CANCELLED: "bad", REJECTED: "bad", FAILED: "bad", DISPUTED: "bad", problem: "bad", offline: "bad", critical: "bad", absent: "bad",
    }[s] || "neutral";
  return <span className={`badge badge-${tone}`}>{label(s)}</span>;
}

export function EmptyState({ icon = "🌱", title, body, action }: { icon?: string; title: ReactNode; body?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty" role="status">
      <div className="empty-icon" aria-hidden>
        <Icon e={icon} size={20} />
      </div>
      <p className="empty-title">{title}</p>
      {body && <p className="muted">{body}</p>}
      {action && <div className="empty-action">{action}</div>}
    </div>
  );
}

export function Loading({ label }: { label?: string }) {
  const t = useT();
  return (
    <div className="loading" role="status" aria-live="polite">
      <span className="spinner" aria-hidden /> {label || t("common.loading")}
    </div>
  );
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const t = useT();
  if (!error) return null;
  const msg = error instanceof ApiError ? error.message : error instanceof Error ? error.message : String(error);
  return (
    <div className="alert-box alert-error" role="alert">
      <span>{msg}</span>
      {onRetry && (
        <Button variant="ghost" size="sm" onClick={onRetry}>
          {t("common.retry")}
        </Button>
      )}
    </div>
  );
}

export function Notice({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "success" | "warn" }) {
  return (
    <div className={`alert-box alert-${tone}`} role={tone === "warn" ? "alert" : "status"}>
      {children}
    </div>
  );
}

type FieldBase = { label: ReactNode; hint?: ReactNode; error?: string };

export function Field({ label, hint, error, ...rest }: FieldBase & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return (
    <div className={`field ${error ? "has-error" : ""}`}>
      <label htmlFor={id}>
        {label}
        {rest.required && <span className="req" aria-hidden> *</span>}
      </label>
      <input id={id} aria-invalid={!!error || undefined} aria-describedby={hint || error ? `${id}-d` : undefined} {...rest} />
      {(hint || error) && (
        <small id={`${id}-d`} className={error ? "field-error" : "muted"}>
          {error || hint}
        </small>
      )}
    </div>
  );
}

export function Select({ label, hint, error, options, placeholder, ...rest }: FieldBase & SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string | number; label: string }[]; placeholder?: string }) {
  const id = useId();
  return (
    <div className={`field ${error ? "has-error" : ""}`}>
      <label htmlFor={id}>
        {label}
        {rest.required && <span className="req" aria-hidden> *</span>}
      </label>
      <select id={id} aria-invalid={!!error || undefined} {...rest}>
        {placeholder !== undefined && <option value="">{placeholder}</option>}
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      {(hint || error) && <small className={error ? "field-error" : "muted"}>{error || hint}</small>}
    </div>
  );
}

export function TextArea({ label, hint, error, ...rest }: FieldBase & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const id = useId();
  return (
    <div className={`field ${error ? "has-error" : ""}`}>
      <label htmlFor={id}>
        {label}
        {rest.required && <span className="req" aria-hidden> *</span>}
      </label>
      <textarea id={id} rows={3} {...rest} />
      {(hint || error) && <small className={error ? "field-error" : "muted"}>{error || hint}</small>}
    </div>
  );
}

export function Check({ label, ...rest }: { label: ReactNode } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="check">
      <input type="checkbox" {...rest} /> <span>{label}</span>
    </label>
  );
}

export function Modal({ open, title, onClose, children, wide }: { open: boolean; title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const openRef = useRef(open);
  openRef.current = open;
  const t = useT();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  // A close we triggered from code (open became false) must not call onClose again: the parent may already
  // have moved on to another dialog. Only user-initiated closes (Esc, ✕) report back.
  const userClosed = () => {
    if (openRef.current) onClose();
  };
  return (
    <dialog ref={ref} className={`modal ${wide ? "modal-wide" : ""}`} onClose={userClosed} aria-labelledby="modal-title">
      {open && (
        <>
          <header className="modal-head">
            <h2 id="modal-title">{title}</h2>
            <button className="icon-btn" onClick={onClose} aria-label={t("common.close")}>
              <X size={20} strokeWidth={1.75} aria-hidden />
            </button>
          </header>
          <div className="modal-body">{children}</div>
        </>
      )}
    </dialog>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((tb) => (
        <button key={tb.id} role="tab" aria-selected={value === tb.id} className={value === tb.id ? "tab active" : "tab"} onClick={() => onChange(tb.id)}>
          {tb.label}
        </button>
      ))}
    </div>
  );
}

export interface Column<R> {
  key: string;
  label: ReactNode;
  render?: (row: R) => ReactNode;
  align?: "right";
}

/** Responsive table: real table on desktop, stacked cards on mobile (via CSS + data-label). */
export function Table<R>({ rows, columns, rowKey, empty, onRowClick }: { rows: R[]; columns: Column<R>[]; rowKey: (r: R) => string | number; empty?: ReactNode; onRowClick?: (r: R) => void }) {
  if (!rows.length) return <>{empty}</>;
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} className={c.align === "right" ? "num" : undefined} scope="col">
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={rowKey(r)}
              onClick={onRowClick ? () => onRowClick(r) : undefined}
              className={onRowClick ? "clickable" : undefined}
              tabIndex={onRowClick ? 0 : undefined}
              onKeyDown={onRowClick ? (e) => e.key === "Enter" && onRowClick(r) : undefined}
            >
              {columns.map((c) => (
                <td key={c.key} data-label={typeof c.label === "string" ? c.label : undefined} className={c.align === "right" ? "num" : undefined}>
                  {c.render ? c.render(r) : String((r as Record<string, unknown>)[c.key] ?? "—")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Small helper to manage a form object state. */
export function useForm<T extends Record<string, unknown>>(initial: T) {
  const [values, setValues] = useState<T>(initial);
  const bind = (name: keyof T & string) => ({
    name,
    value: (values[name] ?? "") as string,
    onChange: (e: { target: { value: string } }) => setValues((v) => ({ ...v, [name]: e.target.value })),
  });
  const set = (name: keyof T & string, value: unknown) => setValues((v) => ({ ...v, [name]: value }));
  return { values, setValues, bind, set, reset: () => setValues(initial) };
}

/** Convert empty strings to null so optional numeric fields are not sent as "" (which the API rejects). */
export function clean<T extends Record<string, unknown>>(v: T): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, val] of Object.entries(v)) out[k] = val === "" ? null : val;
  return out;
}
