/**
 * Admin testing tools UI: the "View as" switcher in the top bar, the amber banner while switched, the farm
 * picker, "Log in as" on a user, and the "Test the app" card on the Admin page.
 */
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Eye, LogIn, ShieldAlert, X } from "lucide-react";
import { Button, Card, ErrorBox, Field, Loading, Modal, Notice } from "./ui";
import { useT } from "../i18n";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { fmt } from "../lib/format";
import { exitSupport, exitViewAs, startSupport, startViewAs, type ViewAs } from "../lib/switch";
import type { Role } from "../lib/types";

export const VIEW_ROLES: ViewAs["role"][] = ["farm_owner", "farm_manager", "worker", "veterinarian", "buyer", "seller"];
const FARM_ROLES = new Set<Role>(["farm_owner", "farm_manager", "worker", "veterinarian"]);

interface AdminFarm {
  id: number;
  name: string;
  owner: string;
  district: string | null;
  state: string | null;
  status: string;
}

/* ------------------------------------------------------------------ choosing a role (and a farm) */

export function useViewAsChooser() {
  const [pending, setPending] = useState<ViewAs["role"] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const choose = async (role: ViewAs["role"] | "admin") => {
    setErr(null);
    if (role === "admin") return exitViewAs();
    if (FARM_ROLES.has(role)) return setPending(role); // pick a farm first
    try {
      await startViewAs({ role, farm_id: null });
    } catch (e) {
      setErr(e);
    }
  };
  const modal = <FarmPicker role={pending} onClose={() => setPending(null)} />;
  return { choose, modal, err };
}

function FarmPicker({ role, onClose }: { role: ViewAs["role"] | null; onClose: () => void }) {
  const t = useT();
  const [q, setQ] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState<number | "none" | null>(null);
  const { data, isLoading, error } = useQuery({
    queryKey: ["switch-farms", q],
    queryFn: () => api<AdminFarm[]>(`/admin/farms?limit=50${q ? `&q=${encodeURIComponent(q)}` : ""}`, { own: true }),
    enabled: !!role,
  });
  const go = async (farm_id: number | null) => {
    if (!role) return;
    setBusy(farm_id ?? "none");
    setErr(null);
    try {
      await startViewAs({ role, farm_id });
    } catch (e) {
      setErr(e);
      setBusy(null);
    }
  };
  const farms = (data || []).filter((f) => f.status === "active");
  return (
    <Modal open={!!role} title={role ? t("sw.pickFarmTitle", { role: t(`role.${role}`) }) : ""} onClose={onClose}>
      <p className="small muted">{t("sw.pickFarmBody")}</p>
      <Field label={t("sw.searchFarms")} value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("sw.searchFarmsPh")} />
      <ErrorBox error={err || error} />
      {isLoading ? (
        <Loading />
      ) : (
        <ul className="sw-farms">
          {farms.map((f) => (
            <li key={f.id}>
              <button type="button" className="sw-farm" onClick={() => go(f.id)} disabled={busy !== null}>
                <strong>{f.name}</strong>
                <small>
                  {[f.district, f.state].filter(Boolean).join(", ") || "—"} · {t("sw.ownedBy", { name: f.owner })}
                </small>
              </button>
            </li>
          ))}
          {!farms.length && <li className="muted small">{t("sw.noFarms")}</li>}
          <li>
            <button type="button" className="sw-farm sw-farm-none" onClick={() => go(null)} disabled={busy !== null}>
              <strong>{t("sw.noFarm")}</strong>
              <small>{t("sw.noFarmHint")}</small>
            </button>
          </li>
        </ul>
      )}
    </Modal>
  );
}

/* ------------------------------------------------------------------ top bar switcher */

export function ViewAsSwitcher() {
  const t = useT();
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const { choose, modal, err } = useViewAsChooser();
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  if (!user?.can_switch) return null;
  const current = user.switch?.mode === "view_as" && user.switch.role ? user.switch.role : "admin";
  return (
    <div className="sw-switcher" ref={box}>
      <button type="button" className="sw-trigger" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)} title={t("sw.viewAsHint")} aria-label={`${t("sw.viewAs")}: ${t(`role.${current}`)}`}>
        <Eye size={16} aria-hidden /> <span className="sw-trigger-label">{t("sw.viewAs")}:</span> <strong className="sw-trigger-role">{t(`role.${current}`)}</strong>
        <ChevronDown size={14} aria-hidden className={open ? "sw-chev open" : "sw-chev"} />
      </button>
      {open && (
        <div className="sw-menu" role="menu" aria-label={t("sw.viewAs")}>
          {(["admin", ...VIEW_ROLES] as const).map((r) => (
            <button
              key={r}
              type="button"
              role="menuitemradio"
              aria-checked={current === r}
              className={current === r ? "is-on" : ""}
              onClick={() => {
                setOpen(false);
                choose(r);
              }}
            >
              {t(`role.${r}`)}
              {FARM_ROLES.has(r as Role) && <small>{t("sw.pickFarm")}</small>}
            </button>
          ))}
        </div>
      )}
      {err ? <span className="sr-only" role="alert">{String((err as Error).message)}</span> : null}
      {modal}
    </div>
  );
}

/* ------------------------------------------------------------------ banner */

export function SwitchBanner() {
  const t = useT();
  const { user } = useAuth();
  const sw = user?.switch;
  const { data: farm } = useQuery({
    queryKey: ["switch-farm-name", sw?.farm_id],
    queryFn: () => api<{ name: string }>(`/farms/${sw!.farm_id}`),
    enabled: !!sw?.farm_id && sw.mode === "view_as",
  });
  const [, tick] = useState(0);
  useEffect(() => {
    if (!sw) return;
    document.documentElement.classList.add("has-switch");
    const id = setInterval(() => tick((n) => n + 1), 30_000); // keep "ends in" fresh
    return () => {
      document.documentElement.classList.remove("has-switch");
      clearInterval(id);
    };
  }, [sw]);
  if (!sw || !user) return null;
  const mins = sw.expires_at ? Math.max(0, Math.round((new Date(sw.expires_at).getTime() - Date.now()) / 60000)) : null;
  return (
    <div className="sw-banner" role="status">
      <ShieldAlert size={16} aria-hidden />
      <span className="sw-banner-text">
        {sw.mode === "view_as" ? (
          <>
            {t("sw.bannerView", { role: t(`role.${sw.role}`) })}
            {sw.role && FARM_ROLES.has(sw.role) ? ` · ${sw.farm_id ? farm?.name || "…" : t("sw.noFarm")}` : ""}
          </>
        ) : (
          <>
            {t("sw.bannerAs", { name: user.full_name, admin: sw.real_admin_name })}
            {mins !== null ? ` · ${t("sw.endsIn", { n: mins })}` : ""}
          </>
        )}
      </span>
      <button type="button" className="sw-exit" onClick={() => (sw.mode === "view_as" ? exitViewAs() : exitSupport())}>
        <X size={14} aria-hidden /> {t("sw.exit")}
      </button>
    </div>
  );
}

/* ------------------------------------------------------------------ log in as */

export function LogInAsButton({ userId, name, roles }: { userId: number; name: string; roles: string[] }) {
  const t = useT();
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  if (!user?.can_switch || user.switch || roles.includes("admin") || userId === user.id) return null;
  const go = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await startSupport(userId, reason.trim());
    } catch (x) {
      setErr(x);
      setBusy(false);
    }
  };
  return (
    <>
      <Button
        size="sm"
        variant="outline"
        onClick={(e) => {
          e.stopPropagation();
          setOpen(true);
        }}
      >
        <LogIn size={14} aria-hidden /> {t("sw.logInAs")}
      </Button>
      <Modal open={open} title={t("sw.logInAsTitle", { name })} onClose={() => setOpen(false)}>
        <form className="form" onSubmit={go} onClick={(e) => e.stopPropagation()}>
          <p>{t("sw.logInAsBody")}</p>
          <Notice tone="warn">{t("sw.logInAsWarn")}</Notice>
          <Field label={t("sw.reason")} value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} placeholder={t("sw.reasonPh")} />
          <ErrorBox error={err} />
          <div className="modal-actions">
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
              {t("common.cancel")}
            </Button>
            <Button type="submit" loading={busy}>
              {t("sw.logInAs")}
            </Button>
          </div>
        </form>
      </Modal>
    </>
  );
}

/* ------------------------------------------------------------------ admin home card */

interface SwitchSession {
  id: number;
  action: string;
  admin: string | null;
  role: string | null;
  target_user: string | null;
  farm: string | null;
  reason: string | null;
  created_at: string;
}

export function TestTheAppCard() {
  const t = useT();
  const { user } = useAuth();
  const { choose, modal, err } = useViewAsChooser();
  const { data, isLoading } = useQuery({ queryKey: ["switch-sessions"], queryFn: () => api<SwitchSession[]>("/admin/switch-sessions?limit=10"), enabled: !!user?.can_switch });
  const ended = new URLSearchParams(window.location.search).get("ended") === "support";
  if (!user?.can_switch) {
    return (
      <Card title={t("sw.testTitle")}>
        <p className="muted">{t("sw.disabled")}</p>
      </Card>
    );
  }
  return (
    <Card title={t("sw.testTitle")} subtitle={t("sw.testSub")}>
      {ended && <Notice>{t("sw.supportEnded")}</Notice>}
      <ErrorBox error={err} />
      <div className="sw-roles">
        {VIEW_ROLES.map((r) => (
          <Button key={r} variant="secondary" onClick={() => choose(r)}>
            <Eye size={15} aria-hidden /> {t(`role.${r}`)}
          </Button>
        ))}
      </div>
      <p className="small muted">{t("sw.testHint")}</p>
      <h3 className="sw-h">{t("sw.recent")}</h3>
      {isLoading ? (
        <Loading />
      ) : !data?.length ? (
        <p className="muted small">{t("sw.noRecent")}</p>
      ) : (
        <ul className="sw-sessions">
          {data.map((s) => (
            <li key={s.id}>
              <span>
                <strong>{s.admin || "—"}</strong> {t(`sw.action.${s.action.replace(/\./g, "_")}`)}{" "}
                <strong>{s.target_user || (s.role ? t(`role.${s.role}`) : "")}</strong>
                {s.farm ? ` · ${s.farm}` : ""}
                {s.reason ? <em className="muted"> — {s.reason}</em> : null}
              </span>
              <small className="muted">{fmt.dateTime(s.created_at)}</small>
            </li>
          ))}
        </ul>
      )}
      {modal}
    </Card>
  );
}
