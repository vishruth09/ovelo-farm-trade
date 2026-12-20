/**
 * Veterinarian workspace, stage 1: dashboard / onboarding, My farms, Connections, Profile & verification.
 * Every number comes from /dashboard/veterinarian (counted from stored records); nothing here is sample data.
 * Server-side rules decide what a vet may see or do; the UI only explains them.
 */
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import {
  AlertTriangle, BadgeCheck, Bird, Building2, CalendarClock, ClipboardPlus, FileText, Link2, Search, ShieldAlert,
  Sparkles, Stethoscope, UserRound,
} from "lucide-react";
import {
  Badge, Button, Card, Check, EmptyState, ErrorBox, Field, LinkButton, Loading, Modal, Notice, PageHeader, PriorityBadge,
  Select, Stat, Tabs, TextArea,
} from "../components/ui";
import { RoleGreeting } from "../components/RoleBadge";
import { useEnumLabel, useT } from "../i18n";
import { api, fetchBlobUrl, get, post, put } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useFarm } from "../lib/farm";
import { fmt } from "../lib/format";

/* ------------------------------------------------------------------ types */

export type VetStatus = "not_submitted" | "pending" | "needs_info" | "verified" | "rejected" | "suspended" | "expired";
interface DocMeta { id: number; filename: string; content_type: string; url: string }
export interface VetProfile {
  user_id: number; full_name: string; verification_status: VetStatus; is_verified: boolean; exists: boolean;
  legal_name?: string | null; qualification?: string | null; registration_number?: string | null;
  registration_council?: string | null; registration_valid_until?: string | null; specializations?: string[];
  experience_years?: number | null; clinic_name?: string | null; clinic_address?: string | null; district?: string | null;
  state?: string | null; service_areas?: string[]; languages?: string[]; consultation_modes?: string[];
  availability_note?: string | null; fee_online?: string | null; fee_visit?: string | null; bio?: string | null;
  accepting_requests?: boolean; status_note?: string | null; submitted_at?: string | null; verified_at?: string | null;
  photo?: DocMeta | null; certificate?: DocMeta | null; signature?: DocMeta | null; supporting_documents?: DocMeta[];
  checklist?: { key: string; done: boolean }[]; missing_for_review?: string[]; email?: string | null; phone?: string | null;
}
interface FarmCard { id: number; name: string; district: string | null; state: string | null; poultry_type: string; owner_name?: string | null; link_status?: string | null }
export interface VetLink {
  id: number; farm_id: number; vet_user_id: number; initiated_by: "farm" | "vet"; status: string; vet_type: "primary" | "consulting";
  scopes: string[]; message: string | null; starts_on: string | null; ends_on: string | null; in_force: boolean; created_at: string;
  decided_at: string | null; closed_at: string | null; close_reason: string | null; farm?: FarmCard; vet?: VetProfile;
}
interface VetDash {
  generated_at: string; verification_status: VetStatus; is_verified: boolean; status_note: string | null; profile_exists: boolean;
  checklist: { key: string; done: boolean }[]; pending_invites: number; pending_requests: number;
  accepting_requests: boolean | null; consultation_modes: string[]; empty: boolean;
  totals?: { farms: number; active_flocks: number; live_birds: number; open_health: number; open_health_by_severity: Record<string, number>; alerts: number; followups_due: number; followups_overdue: number };
  farms: { id: number; name: string; district?: string | null; state?: string | null; poultry_type?: string; vet_type?: string | null; scopes?: string[]; sheds?: number; active_flocks?: number; live_birds?: number; open_health?: number; alerts?: number; last_visit?: string | null }[];
  batches?: { id: number; farm_id: number; code: string; shed: string; breed: string | null; age_days: number; live_birds: number; mortality_today: number; mortality_7d: number; mortality_pct: string }[];
  open_health?: { id: number; farm_id: number; shed: string; observed_on: string; severity: string; observations: string; affected_count: number | null }[];
  alerts?: { id: number; farm_id: number; priority: string; category: string; title: string; message: string; last_seen_at: string }[];
  followups?: { id: number; farm_id: number; follow_up_date: string; overdue: boolean; findings: string }[];
}

const STATUS_TONE: Record<VetStatus, string> = {
  not_submitted: "neutral", pending: "warn", needs_info: "warn", verified: "good", rejected: "bad", suspended: "bad", expired: "bad",
};

export function VetStatusBadge({ s }: { s: VetStatus }) {
  const t = useT();
  return (
    <Badge tone={STATUS_TONE[s]}>
      {s === "verified" && <BadgeCheck size={13} strokeWidth={2} aria-hidden />} {t(`vw.status.${s}`)}
    </Badge>
  );
}

function useVetDash() {
  return useQuery({ queryKey: ["vet-dashboard"], queryFn: () => get<VetDash>("/dashboard/veterinarian") });
}

/* ------------------------------------------------------------------ dashboard / onboarding */

export function VetHome() {
  const t = useT();
  const { user } = useAuth();
  const { data, isLoading, error, refetch } = useVetDash();
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={refetch} />;
  if (!data) return null;
  const first = (user?.full_name || "").trim().split(/\s+/)[0];
  return (
    <>
      <div className="dash-head">
        <RoleGreeting name={first} />
        <p className="greet-date muted">
          {t("vw.dataAt", { time: fmt.dateTime(data.generated_at) })}
        </p>
      </div>
      {data.empty ? <VetOnboarding d={data} /> : <VetDashboard d={data} />}
    </>
  );
}

function VerificationCard({ d }: { d: Pick<VetDash, "verification_status" | "status_note" | "checklist" | "profile_exists"> }) {
  const t = useT();
  const done = d.checklist.filter((c) => c.done).length;
  const pct = Math.round((done / d.checklist.length) * 100);
  const s = d.verification_status;
  const cta: Record<VetStatus, string> = {
    not_submitted: d.profile_exists ? "vw.ctaFinish" : "vw.ctaStart", pending: "vw.ctaView", needs_info: "vw.ctaFix",
    verified: "vw.ctaView", rejected: "vw.ctaFix", suspended: "vw.ctaView", expired: "vw.ctaRenew",
  };
  return (
    <Card title={t("vw.verifTitle")} subtitle={t(`vw.verifSub.${s}`)} tag={<VetStatusBadge s={s} />}>
      {d.status_note && s !== "verified" && <Notice tone="warn">{d.status_note}</Notice>}
      <div className="vw-progress" aria-label={t("vw.profileProgress", { done, total: d.checklist.length })}>
        <div className="vw-progress-bar"><span style={{ width: `${pct}%` }} /></div>
        <small className="muted">{t("vw.profileProgress", { done, total: d.checklist.length })}</small>
      </div>
      <ul className="vw-checklist">
        {d.checklist.map((c) => (
          <li key={c.key} className={c.done ? "is-done" : ""}>
            <span className="vw-tick" aria-hidden>{c.done ? "✓" : ""}</span> {t(`vw.check.${c.key}`)}
            <span className="sr-only">{c.done ? t("vw.done") : t("vw.todo")}</span>
          </li>
        ))}
      </ul>
      <div className="vw-actions">
        <LinkButton to="/vet/profile" variant={s === "verified" ? "outline" : "primary"} size="sm">{t(cta[s])}</LinkButton>
      </div>
    </Card>
  );
}

function VetOnboarding({ d }: { d: VetDash }) {
  const t = useT();
  return (
    <>
      <Card className="vw-welcome">
        <div className="vw-welcome-row">
          <span className="vw-welcome-icon" aria-hidden><Stethoscope size={22} strokeWidth={1.75} /></span>
          <div>
            <h2 className="vw-welcome-title">{t("vw.welcomeTitle")}</h2>
            <p className="muted">{t("vw.welcomeBody")}</p>
          </div>
        </div>
      </Card>
      <div className="grid-2">
        <VerificationCard d={d} />
        <Card title={t("vw.connectTitle")} subtitle={t("vw.connectSub")}>
          <ul className="vw-kv">
            <li><span>{t("vw.pendingInvites")}</span><strong>{fmt.int(d.pending_invites)}</strong></li>
            <li><span>{t("vw.pendingRequests")}</span><strong>{fmt.int(d.pending_requests)}</strong></li>
          </ul>
          <div className="vw-actions">
            {d.pending_invites > 0 && <LinkButton to="/vet/connections?tab=invites" size="sm">{t("vw.viewInvites")}</LinkButton>}
            <LinkButton to="/vet/connections?tab=find" size="sm" variant={d.pending_invites > 0 ? "outline" : "primary"}>{t("vw.findFarm")}</LinkButton>
          </div>
          <p className="muted small">{t("vw.connectNote")}</p>
        </Card>
      </div>
      <div className="grid-2">
        <Card title={t("vw.servicesTitle")} subtitle={t("vw.servicesSub")}>
          {d.consultation_modes.length ? (
            <p>{d.consultation_modes.map((m) => t(`vw.mode.${m}`)).join(" · ")}</p>
          ) : (
            <p className="muted">{t("vw.servicesNone")}</p>
          )}
          {d.accepting_requests === false && <Notice tone="warn">{t("vw.notAccepting")}</Notice>}
          <div className="vw-actions"><LinkButton to="/vet/profile#services" size="sm" variant="outline">{t("vw.setServices")}</LinkButton></div>
        </Card>
        <Card title={t("vw.helpTitle")} subtitle={t("vw.helpSub")}>
          <ul className="vw-steps">
            <li>{t("vw.help1")}</li>
            <li>{t("vw.help2")}</li>
            <li>{t("vw.help3")}</li>
          </ul>
        </Card>
      </div>
    </>
  );
}

function VetDashboard({ d }: { d: VetDash }) {
  const t = useT();
  const nav = useNavigate();
  const { farm, setFarmId } = useFarm();
  const tot = d.totals!;
  const farmName = (id: number) => d.farms.find((f) => f.id === id)?.name || "";
  const canClinical = d.is_verified && (!farm || (d.farms.find((f) => f.id === farm.id)?.scopes || []).includes("clinical_records"));
  const attention = useMemo(() => {
    const rank: Record<string, number> = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };
    const items: { key: string; rank: number; farm_id: number; title: string; meta: string; tone: string; to: string }[] = [];
    (d.alerts || []).forEach((a) => items.push({ key: `a${a.id}`, rank: rank[a.priority] ?? 3, farm_id: a.farm_id, title: a.title, meta: t(`priority.${a.priority}`), tone: a.priority, to: "/alerts" }));
    (d.open_health || []).filter((h) => h.severity === "critical" || h.severity === "high").forEach((h) => items.push({ key: `h${h.id}`, rank: rank[h.severity], farm_id: h.farm_id, title: `${h.shed}: ${h.observations}`, meta: fmt.date(h.observed_on), tone: h.severity, to: "/health" }));
    (d.followups || []).filter((f) => f.overdue).forEach((f) => items.push({ key: `f${f.id}`, rank: 1.5, farm_id: f.farm_id, title: f.findings, meta: t("vw.followupOverdue", { date: fmt.date(f.follow_up_date) }), tone: "high", to: "/health" }));
    return items.sort((a, b) => a.rank - b.rank).slice(0, 8);
  }, [d, t]);
  const openFarm = (id: number, to: string) => {
    setFarmId(id);
    nav(to);
  };
  return (
    <>
      {!d.is_verified && (
        <Notice tone="warn">
          {t("vw.clinicalLocked", { status: t(`vw.status.${d.verification_status}`) })}{" "}
          <a href="/vet/profile" onClick={(e) => { e.preventDefault(); nav("/vet/profile"); }}>{t("vw.ctaView")}</a>
        </Notice>
      )}
      <div className="stats stats-5">
        <Stat icon={Building2} label={t("vw.stat.farms")} value={fmt.int(tot.farms)} to="/vet/farms" />
        <Stat icon={Bird} label={t("vw.stat.flocks")} value={fmt.int(tot.active_flocks)} hint={t("vw.stat.birds", { n: fmt.int(tot.live_birds) })} />
        <Stat icon={Stethoscope} label={t("vw.stat.health")} value={fmt.int(tot.open_health)} hint={tot.open_health_by_severity.critical ? t("vw.stat.critical", { n: tot.open_health_by_severity.critical }) : undefined} tone={tot.open_health_by_severity.critical || tot.open_health_by_severity.high ? "bad" : tot.open_health ? "warn" : undefined} to="/health" />
        <Stat icon={AlertTriangle} label={t("vw.stat.alerts")} value={fmt.int(tot.alerts)} tone={tot.alerts ? "bad" : undefined} to="/alerts" />
        <Stat icon={CalendarClock} label={t("vw.stat.followups")} value={fmt.int(tot.followups_due)} hint={tot.followups_overdue ? t("vw.stat.overdue", { n: tot.followups_overdue }) : undefined} tone={tot.followups_overdue ? "warn" : undefined} />
      </div>

      <section className="qa-section" aria-label={t("vw.quickActions")}>
        <div className="vw-quick">
          <Button size="sm" disabled={!farm || !canClinical} title={!d.is_verified ? t("vw.needVerified") : !canClinical ? t("vw.needScope") : undefined} onClick={() => nav("/health?new=vet")}>
            <ClipboardPlus size={16} aria-hidden /> {t("vw.qa.visit")}
          </Button>
          <Button size="sm" variant="outline" onClick={() => nav("/vet/connections?tab=find")}><Link2 size={16} aria-hidden /> {t("vw.qa.connect")}</Button>
          {farm && (
            <Button size="sm" variant="outline" onClick={() => window.dispatchEvent(new CustomEvent("ovelo:open-ai"))}>
              <Sparkles size={16} aria-hidden /> {t("vw.qa.ai")}
            </Button>
          )}
        </div>
        {!d.is_verified && <p className="muted small">{t("vw.needVerified")}</p>}
      </section>

      <div className="grid-2">
        <Card title={t("vw.attention")} subtitle={t("vw.attentionSub")}>
          {attention.length === 0 ? (
            <EmptyState icon="✅" title={t("vw.attentionNone")} />
          ) : (
            <ul className="vw-attention">
              {attention.map((a) => (
                <li key={a.key}>
                  <PriorityBadge p={a.tone} />
                  <button type="button" className="vw-link" onClick={() => openFarm(a.farm_id, a.to)}>
                    <strong>{farmName(a.farm_id)}</strong> — {a.title}
                  </button>
                  <small className="muted">{a.meta}</small>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title={t("vw.myFarms")} subtitle={t("vw.myFarmsSub")} actions={<LinkButton to="/vet/farms" size="sm" variant="ghost">{t("vw.seeAll")}</LinkButton>}>
          <ul className="vw-farm-mini">
            {d.farms.slice(0, 5).map((f) => (
              <li key={f.id}>
                <button type="button" className="vw-link" onClick={() => openFarm(f.id, "/farm")}>
                  <strong>{f.name}</strong>
                  <small className="muted">{[f.district, f.state].filter(Boolean).join(", ") || "—"}</small>
                </button>
                <span className="vw-farm-mini-stats">
                  {f.vet_type && <Badge tone={f.vet_type === "primary" ? "good" : "neutral"}>{t(`vw.type.${f.vet_type}`)}</Badge>}
                  <small>{t("vw.birdsN", { n: fmt.int(f.live_birds || 0) })}</small>
                  {f.alerts ? <Badge tone="bad">{t("vw.alertsN", { n: f.alerts })}</Badge> : null}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <Card title={t("vet.batches")} subtitle={t("vw.flocksSub")}>
        {!d.batches?.length ? (
          <EmptyState icon="🐣" title={t("empty.batches")} />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>{t("nav.farm")}</th>
                  <th>{t("batch.code")}</th>
                  <th>{t("vw.breed")}</th>
                  <th className="num">{t("batch.age")}</th>
                  <th className="num">{t("stat.liveBirds")}</th>
                  <th className="num">{t("stat.mortalityToday")}</th>
                  <th className="num">{t("stat.mortality7d")}</th>
                  <th className="num">{t("stat.mortalityPct")}</th>
                </tr>
              </thead>
              <tbody>
                {d.batches.map((b) => (
                  <tr key={b.id}>
                    <td data-label={t("nav.farm")}>{farmName(b.farm_id)} · {b.shed}</td>
                    <td data-label={t("batch.code")}>{b.code}</td>
                    <td data-label={t("vw.breed")}>{b.breed || <span className="muted">{t("vw.notRecorded")}</span>}</td>
                    <td className="num" data-label={t("batch.age")}>{b.age_days}</td>
                    <td className="num" data-label={t("stat.liveBirds")}>{fmt.int(b.live_birds)}</td>
                    <td className="num" data-label={t("stat.mortalityToday")}>{fmt.int(b.mortality_today)}</td>
                    <td className="num" data-label={t("stat.mortality7d")}>{fmt.int(b.mortality_7d)}</td>
                    <td className="num" data-label={t("stat.mortalityPct")}>{fmt.pct(b.mortality_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <p className="muted small">{t("vet.aiNote")}</p>
    </>
  );
}

/* ------------------------------------------------------------------ my farms */

export function VetFarmsPage() {
  const t = useT();
  const enumLabel = useEnumLabel();
  const nav = useNavigate();
  const { setFarmId } = useFarm();
  const { data, isLoading, error, refetch } = useVetDash();
  const [view, setView] = useState<"cards" | "list">("cards");
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={refetch} />;
  const farms = data?.farms || [];
  const open = (id: number, to = "/farm") => {
    setFarmId(id);
    nav(to);
  };
  return (
    <>
      <PageHeader
        title={t("vw.myFarms")}
        subtitle={t("vw.myFarmsCount", { n: farms.length })}
        actions={
          <>
            <Tabs value={view} onChange={setView} tabs={[{ id: "cards", label: t("vw.viewCards") }, { id: "list", label: t("vw.viewList") }]} />
            <LinkButton to="/vet/connections?tab=find" size="sm">{t("vw.findFarm")}</LinkButton>
          </>
        }
      />
      {!farms.length ? (
        <EmptyState icon="🏠" title={t("empty.vetFarms")} body={t("vw.noFarmsBody")} action={<LinkButton to="/vet/connections?tab=find">{t("vw.findFarm")}</LinkButton>} />
      ) : view === "cards" ? (
        <div className="vw-farm-grid">
          {farms.map((f) => (
            <Card key={f.id} className="vw-farm-card">
              <div className="vw-farm-card-head">
                <div>
                  <h3>{f.name}</h3>
                  <small className="muted">{[f.district, f.state].filter(Boolean).join(", ") || t("vw.noLocation")} · {f.poultry_type ? enumLabel(f.poultry_type) : ""}</small>
                </div>
                {f.vet_type && <Badge tone={f.vet_type === "primary" ? "good" : "neutral"}>{t(`vw.type.${f.vet_type}`)}</Badge>}
              </div>
              <dl className="vw-dl">
                <div><dt>{t("vw.sheds")}</dt><dd>{fmt.int(f.sheds || 0)}</dd></div>
                <div><dt>{t("vw.stat.flocks")}</dt><dd>{fmt.int(f.active_flocks || 0)}</dd></div>
                <div><dt>{t("stat.liveBirds")}</dt><dd>{fmt.int(f.live_birds || 0)}</dd></div>
                <div><dt>{t("vw.stat.health")}</dt><dd>{fmt.int(f.open_health || 0)}</dd></div>
                <div><dt>{t("vw.stat.alerts")}</dt><dd className={f.alerts ? "tone-bad" : ""}>{fmt.int(f.alerts || 0)}</dd></div>
                <div><dt>{t("vw.lastVisit")}</dt><dd>{f.last_visit ? fmt.date(f.last_visit) : t("vw.never")}</dd></div>
              </dl>
              {!(f.scopes || []).includes("clinical_records") && <p className="muted small">{t("vw.readOnlyFarm")}</p>}
              <div className="vw-actions">
                <Button size="sm" onClick={() => open(f.id)}>{t("vw.openFarm")}</Button>
                <Button size="sm" variant="outline" onClick={() => open(f.id, "/health")}>{t("nav.health")}</Button>
              </div>
            </Card>
          ))}
        </div>
      ) : (
        <Card>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>{t("nav.farm")}</th><th>{t("vw.location")}</th><th>{t("vw.role")}</th>
                  <th className="num">{t("vw.stat.flocks")}</th><th className="num">{t("stat.liveBirds")}</th>
                  <th className="num">{t("vw.stat.health")}</th><th className="num">{t("vw.stat.alerts")}</th><th>{t("vw.lastVisit")}</th>
                </tr>
              </thead>
              <tbody>
                {farms.map((f) => (
                  <tr key={f.id} className="clickable" onClick={() => open(f.id)}>
                    <td data-label={t("nav.farm")}><strong>{f.name}</strong></td>
                    <td data-label={t("vw.location")}>{[f.district, f.state].filter(Boolean).join(", ") || "—"}</td>
                    <td data-label={t("vw.role")}>{f.vet_type ? t(`vw.type.${f.vet_type}`) : "—"}</td>
                    <td className="num" data-label={t("vw.stat.flocks")}>{fmt.int(f.active_flocks || 0)}</td>
                    <td className="num" data-label={t("stat.liveBirds")}>{fmt.int(f.live_birds || 0)}</td>
                    <td className="num" data-label={t("vw.stat.health")}>{fmt.int(f.open_health || 0)}</td>
                    <td className="num" data-label={t("vw.stat.alerts")}>{fmt.int(f.alerts || 0)}</td>
                    <td data-label={t("vw.lastVisit")}>{f.last_visit ? fmt.date(f.last_visit) : t("vw.never")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </>
  );
}

/* ------------------------------------------------------------------ connections */

type ConnTab = "invites" | "requests" | "connected" | "find" | "history";

export function VetConnectionsPage() {
  const t = useT();
  const qc = useQueryClient();
  const initial = (new URLSearchParams(window.location.search).get("tab") as ConnTab) || "invites";
  const [tab, setTab] = useState<ConnTab>(initial);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const { data = [], isLoading, error, refetch } = useQuery({ queryKey: ["vet-links"], queryFn: () => get<VetLink[]>("/vet/connections") });
  const act = useMutation({
    mutationFn: ({ id, action }: { id: number; action: string }) => post<VetLink>(`/vet/connections/${id}/${action}`),
    onSuccess: (l) => {
      setErr(null);
      setMsg(t(`vw.done.${l.status}`, { farm: l.farm?.name }));
      qc.invalidateQueries({ queryKey: ["vet-links"] });
      qc.invalidateQueries({ queryKey: ["vet-dashboard"] });
      qc.invalidateQueries({ queryKey: ["farms"] });
    },
    onError: setErr,
  });
  const [confirmLeave, setConfirmLeave] = useState<VetLink | null>(null);
  const invites = data.filter((l) => l.status === "pending" && l.initiated_by === "farm");
  const requests = data.filter((l) => l.status === "pending" && l.initiated_by === "vet");
  const connected = data.filter((l) => l.status === "accepted");
  const history = data.filter((l) => !["pending", "accepted"].includes(l.status));
  const count = (n: number) => (n ? ` (${n})` : "");
  return (
    <>
      <PageHeader title={t("vw.connections")} subtitle={t("vw.connectionsSub")} />
      <Tabs
        value={tab}
        onChange={(v) => { setTab(v); setMsg(null); setErr(null); }}
        tabs={[
          { id: "invites", label: t("vw.tab.invites") + count(invites.length) },
          { id: "requests", label: t("vw.tab.requests") + count(requests.length) },
          { id: "connected", label: t("vw.tab.connected") + count(connected.length) },
          { id: "find", label: t("vw.tab.find") },
          { id: "history", label: t("vw.tab.history") },
        ]}
      />
      {msg && <Notice tone="success">{msg}</Notice>}
      {err ? <ErrorBox error={err} /> : null}
      {isLoading ? <Loading /> : error ? <ErrorBox error={error} onRetry={refetch} /> : (
        <>
          {tab === "invites" && (
            <LinkList rows={invites} empty={t("vw.noInvites")} render={(l) => (
              <>
                <Button size="sm" loading={act.isPending} onClick={() => act.mutate({ id: l.id, action: "accept" })}>{t("vw.accept")}</Button>
                <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate({ id: l.id, action: "decline" })}>{t("vw.decline")}</Button>
              </>
            )} />
          )}
          {tab === "requests" && (
            <LinkList rows={requests} empty={t("vw.noRequests")} render={(l) => (
              <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate({ id: l.id, action: "cancel" })}>{t("vw.cancelRequest")}</Button>
            )} />
          )}
          {tab === "connected" && (
            <LinkList rows={connected} empty={t("vw.noConnected")} render={(l) => (
              <Button size="sm" variant="ghost" onClick={() => setConfirmLeave(l)}>{t("vw.leave")}</Button>
            )} />
          )}
          {tab === "find" && <FarmSearch onRequested={() => { setTab("requests"); setMsg(t("vw.requestSent")); }} />}
          {tab === "history" && <LinkList rows={history} empty={t("vw.noHistory")} />}
        </>
      )}
      <Modal open={!!confirmLeave} title={t("vw.leaveTitle")} onClose={() => setConfirmLeave(null)}>
        <p>{t("vw.leaveBody", { farm: confirmLeave?.farm?.name })}</p>
        <div className="modal-actions">
          <Button variant="outline" onClick={() => setConfirmLeave(null)}>{t("common.cancel")}</Button>
          <Button variant="danger" loading={act.isPending} onClick={() => { act.mutate({ id: confirmLeave!.id, action: "leave" }); setConfirmLeave(null); }}>{t("vw.leave")}</Button>
        </div>
      </Modal>
    </>
  );
}

function LinkList({ rows, empty, render }: { rows: VetLink[]; empty: string; render?: (l: VetLink) => ReactNode }) {
  const t = useT();
  const enumLabel = useEnumLabel();
  if (!rows.length) return <Card><EmptyState icon="🔗" title={empty} /></Card>;
  return (
    <div className="vw-link-list">
      {rows.map((l) => (
        <Card key={l.id} className="vw-link-card">
          <div className="vw-link-main">
            <div>
              <h3>{l.farm?.name}</h3>
              <small className="muted">
                {[l.farm?.district, l.farm?.state].filter(Boolean).join(", ") || t("vw.noLocation")} · {l.farm ? enumLabel(l.farm.poultry_type) : ""}
                {l.farm?.owner_name ? ` · ${t("vw.owner")}: ${l.farm.owner_name}` : ""}
              </small>
              <p className="vw-link-meta">
                <Badge tone={l.vet_type === "primary" ? "good" : "neutral"}>{t(`vw.type.${l.vet_type}`)}</Badge>{" "}
                <Badge tone={l.status === "accepted" ? (l.in_force ? "good" : "warn") : l.status === "pending" ? "warn" : "neutral"}>
                  {l.status === "accepted" && !l.in_force ? t("vw.notInForce") : t(`vw.link.${l.status}`)}
                </Badge>{" "}
                <small className="muted">{l.scopes.map((s) => t(`vw.scope.${s}`)).join(" · ")}</small>
              </p>
              {(l.starts_on || l.ends_on) && <small className="muted">{t("vw.period", { from: l.starts_on ? fmt.date(l.starts_on) : "—", to: l.ends_on ? fmt.date(l.ends_on) : t("vw.noEnd") })}</small>}
              {l.message && <p className="vw-quote">“{l.message}”</p>}
              {l.close_reason && <p className="muted small">{t("vw.reason")}: {l.close_reason}</p>}
            </div>
            {render && <div className="vw-link-actions">{render(l)}</div>}
          </div>
        </Card>
      ))}
    </div>
  );
}

function FarmSearch({ onRequested }: { onRequested: () => void }) {
  const t = useT();
  const enumLabel = useEnumLabel();
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const [pick, setPick] = useState<FarmCard | null>(null);
  const [message, setMessage] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const { data, isFetching, error } = useQuery({
    queryKey: ["vet-farm-search", term],
    queryFn: () => get<FarmCard[]>(`/vet/farms/search?q=${encodeURIComponent(term)}`),
    enabled: term.length >= 2,
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTerm(q.trim());
  };
  const send = async () => {
    if (!pick) return;
    setBusy(true);
    setErr(null);
    try {
      await post("/vet/connections", { farm_id: pick.id, message: message.trim() || null });
      qc.invalidateQueries({ queryKey: ["vet-links"] });
      qc.invalidateQueries({ queryKey: ["vet-dashboard"] });
      setPick(null);
      setMessage("");
      onRequested();
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title={t("vw.findTitle")} subtitle={t("vw.findSub")}>
      <form className="vw-search" onSubmit={submit} role="search">
        <Field label={t("vw.searchLabel")} value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("vw.searchPh")} minLength={2} />
        <Button type="submit" disabled={q.trim().length < 2}><Search size={16} aria-hidden /> {t("vw.search")}</Button>
      </form>
      {error ? <ErrorBox error={error} /> : null}
      {term.length >= 2 && (isFetching ? <Loading /> : !data?.length ? (
        <EmptyState icon="🔍" title={t("vw.noFarmsFound")} body={t("vw.noFarmsFoundBody")} />
      ) : (
        <ul className="vw-results">
          {data.map((f) => (
            <li key={f.id}>
              <div>
                <strong>{f.name}</strong>
                <small className="muted">{[f.district, f.state].filter(Boolean).join(", ") || t("vw.noLocation")} · {enumLabel(f.poultry_type)}</small>
              </div>
              {f.link_status ? <Badge tone="warn">{t(`vw.link.${f.link_status}`)}</Badge> : <Button size="sm" variant="outline" onClick={() => setPick(f)}>{t("vw.requestAccess")}</Button>}
            </li>
          ))}
        </ul>
      ))}
      <p className="muted small">{t("vw.searchPrivacy")}</p>
      <Modal open={!!pick} title={t("vw.requestTitle", { farm: pick?.name })} onClose={() => setPick(null)}>
        <p className="muted">{t("vw.requestBody")}</p>
        <TextArea label={t("vw.messageLabel")} value={message} onChange={(e) => setMessage(e.target.value)} maxLength={1000} rows={3} placeholder={t("vw.messagePh")} />
        {err ? <ErrorBox error={err} /> : null}
        <div className="modal-actions">
          <Button variant="outline" onClick={() => setPick(null)}>{t("common.cancel")}</Button>
          <Button loading={busy} onClick={send}>{t("vw.sendRequest")}</Button>
        </div>
      </Modal>
    </Card>
  );
}

/* ------------------------------------------------------------------ profile & verification */

const MODES = ["video", "audio", "text", "in_person"] as const;
const SPECS = ["broiler", "layer", "breeder", "hatchery", "country_chicken", "pathology", "nutrition", "vaccination", "biosecurity", "epidemiology", "other"] as const;
const list = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

export function VetProfilePage() {
  const t = useT();
  const qc = useQueryClient();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["vet-profile"], queryFn: () => get<VetProfile>("/vet/profile") });
  const history = useQuery({ queryKey: ["vet-history"], queryFn: () => get<{ id: number; from_status: string; to_status: VetStatus; note: string | null; created_at: string }[]>("/vet/verification/history") });
  const [f, setF] = useState<Record<string, unknown> | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState<"save" | "submit" | null>(null);
  const [docs, setDocs] = useState<Record<string, DocMeta | null>>({});
  const [confirmSubmit, setConfirmSubmit] = useState(false);

  useEffect(() => {
    if (!data || f) return;
    setF({
      legal_name: data.legal_name || data.full_name || "", qualification: data.qualification || "",
      registration_number: data.registration_number || "", registration_council: data.registration_council || "",
      registration_valid_until: data.registration_valid_until || "", specializations: data.specializations || [],
      experience_years: data.experience_years ?? "", clinic_name: data.clinic_name || "", clinic_address: data.clinic_address || "",
      district: data.district || "", state: data.state || "", service_areas: (data.service_areas || []).join(", "),
      languages: (data.languages || []).join(", "), consultation_modes: data.consultation_modes || [],
      availability_note: data.availability_note || "", fee_online: data.fee_online ?? "", fee_visit: data.fee_visit ?? "",
      bio: data.bio || "", accepting_requests: data.accepting_requests ?? true,
    });
    setDocs({ photo: data.photo || null, certificate: data.certificate || null, signature: data.signature || null });
  }, [data, f]);

  if (isLoading || !f) return error ? <ErrorBox error={error} onRetry={refetch} /> : <Loading />;
  if (!data) return null;
  const set = (k: string, v: unknown) => setF({ ...f, [k]: v });
  const toggle = (k: "specializations" | "consultation_modes", v: string) => {
    const cur = (f[k] as string[]) || [];
    set(k, cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v]);
  };
  const payload = () => ({
    legal_name: f.legal_name || null, qualification: f.qualification || null, registration_number: f.registration_number || null,
    registration_council: f.registration_council || null, registration_valid_until: f.registration_valid_until || null,
    specializations: f.specializations, experience_years: f.experience_years === "" ? null : Number(f.experience_years),
    clinic_name: f.clinic_name || null, clinic_address: f.clinic_address || null, district: f.district || null, state: f.state || null,
    service_areas: list(String(f.service_areas)), languages: list(String(f.languages)), consultation_modes: f.consultation_modes,
    availability_note: f.availability_note || null, fee_online: f.fee_online === "" ? null : String(f.fee_online),
    fee_visit: f.fee_visit === "" ? null : String(f.fee_visit), bio: f.bio || null, accepting_requests: !!f.accepting_requests,
    photo_document_id: docs.photo?.id ?? null, certificate_document_id: docs.certificate?.id ?? null,
    signature_document_id: docs.signature?.id ?? null, supporting_document_ids: (data.supporting_documents || []).map((d) => d.id),
  });
  const save = async (e?: FormEvent) => {
    e?.preventDefault();
    setBusy("save");
    setErr(null);
    setMsg(null);
    try {
      const before = data.verification_status;
      const p = await put<VetProfile>("/vet/profile", payload());
      qc.setQueryData(["vet-profile"], p);
      qc.invalidateQueries({ queryKey: ["vet-dashboard"] });
      qc.invalidateQueries({ queryKey: ["vet-history"] });
      setMsg(before !== p.verification_status && p.verification_status === "pending" ? t("vw.savedReReview") : t("vw.saved"));
    } catch (e2) {
      setErr(e2);
    } finally {
      setBusy(null);
    }
  };
  const submit = async () => {
    setConfirmSubmit(false);
    setBusy("submit");
    setErr(null);
    setMsg(null);
    try {
      await put<VetProfile>("/vet/profile", payload());
      const p = await post<VetProfile>("/vet/verification/submit");
      qc.setQueryData(["vet-profile"], p);
      qc.invalidateQueries({ queryKey: ["vet-dashboard"] });
      qc.invalidateQueries({ queryKey: ["vet-history"] });
      setMsg(t("vw.submitted"));
    } catch (e2) {
      setErr(e2);
    } finally {
      setBusy(null);
    }
  };
  const s = data.verification_status;
  const canSubmit = ["not_submitted", "needs_info", "rejected", "expired"].includes(s);
  return (
    <>
      <PageHeader title={t("vw.profileTitle")} subtitle={t("vw.profileSub")} actions={<VetStatusBadge s={s} />} />
      <Card className={`vw-status vw-status-${s}`}>
        <div className="vw-status-row">
          <span className="vw-status-icon" aria-hidden>{s === "verified" ? <BadgeCheck size={20} /> : s === "suspended" || s === "rejected" || s === "expired" ? <ShieldAlert size={20} /> : <FileText size={20} />}</span>
          <div>
            <strong>{t(`vw.status.${s}`)}</strong>
            <p className="muted">{t(`vw.verifSub.${s}`)}</p>
            {data.status_note && s !== "verified" && <p className="vw-quote">{t("vw.reviewerNote")}: {data.status_note}</p>}
            {s === "verified" && data.verified_at && <small className="muted">{t("vw.verifiedOn", { date: fmt.date(data.verified_at) })}</small>}
          </div>
          {canSubmit && (
            <Button className="vw-status-cta" loading={busy === "submit"} onClick={() => setConfirmSubmit(true)}>{t("vw.submitReview")}</Button>
          )}
        </div>
        {canSubmit && !!data.missing_for_review?.length && (
          <p className="muted small">{t("vw.missing")}: {data.missing_for_review.map((m) => t(`vw.field.${m}`)).join(", ")}</p>
        )}
      </Card>
      {msg && <Notice tone="success">{msg}</Notice>}
      {err ? <ErrorBox error={err} /> : null}
      <form onSubmit={save} className="vw-form">
        <Card title={t("vw.secCredentials")} subtitle={t("vw.secCredentialsSub")}>
          <div className="form-grid">
            <Field label={t("vw.field.legal_name")} value={String(f.legal_name)} onChange={(e) => set("legal_name", e.target.value)} maxLength={150} required />
            <Field label={t("vw.field.qualification")} hint={t("vw.qualHint")} value={String(f.qualification)} onChange={(e) => set("qualification", e.target.value)} maxLength={150} />
            <Field label={t("vw.field.registration_number")} value={String(f.registration_number)} onChange={(e) => set("registration_number", e.target.value)} maxLength={60} />
            <Field label={t("vw.field.registration_council")} hint={t("vw.councilHint")} value={String(f.registration_council)} onChange={(e) => set("registration_council", e.target.value)} maxLength={150} />
            <Field label={t("vw.field.registration_valid_until")} hint={t("vw.validHint")} type="date" value={String(f.registration_valid_until)} onChange={(e) => set("registration_valid_until", e.target.value)} />
            <Field label={t("vw.field.experience_years")} type="number" min={0} max={70} value={String(f.experience_years)} onChange={(e) => set("experience_years", e.target.value)} />
          </div>
          <p className="muted small">{t("vw.credentialsNote")}</p>
        </Card>
        <Card title={t("vw.secDocuments")} subtitle={t("vw.secDocumentsSub")}>
          <div className="vw-docs">
            <DocSlot userId={data.user_id} label={t("vw.field.certificate_document_id")} hint={t("vw.certHint")} kind="certificate" doc={docs.certificate} onChange={(d) => setDocs({ ...docs, certificate: d })} required />
            <DocSlot userId={data.user_id} label={t("vw.field.photo_document_id")} hint={t("vw.photoHint")} kind="photo" accept="image/jpeg,image/png,image/webp" doc={docs.photo} onChange={(d) => setDocs({ ...docs, photo: d })} />
            <DocSlot userId={data.user_id} label={t("vw.field.signature_document_id")} hint={t("vw.sigHint")} kind="document" accept="image/jpeg,image/png,image/webp" doc={docs.signature} onChange={(d) => setDocs({ ...docs, signature: d })} />
          </div>
          <p className="muted small">{t("vw.docsPrivate")}</p>
        </Card>
        <Card title={t("vw.secPractice")}>
          <div className="form-grid">
            <Field label={t("vw.clinic")} value={String(f.clinic_name)} onChange={(e) => set("clinic_name", e.target.value)} maxLength={150} />
            <Field label={t("vw.district")} value={String(f.district)} onChange={(e) => set("district", e.target.value)} maxLength={120} />
            <Field label={t("vw.state")} value={String(f.state)} onChange={(e) => set("state", e.target.value)} maxLength={120} />
            <Field label={t("vw.serviceAreas")} hint={t("vw.commaHint")} value={String(f.service_areas)} onChange={(e) => set("service_areas", e.target.value)} />
            <Field label={t("vw.languages")} hint={t("vw.commaHint")} value={String(f.languages)} onChange={(e) => set("languages", e.target.value)} />
          </div>
          <TextArea label={t("vw.clinicAddress")} value={String(f.clinic_address)} onChange={(e) => set("clinic_address", e.target.value)} rows={2} maxLength={1000} />
          <fieldset className="vw-chips">
            <legend>{t("vw.specializations")}</legend>
            {SPECS.map((x) => (
              <label key={x} className={`chip${(f.specializations as string[]).includes(x) ? " is-on" : ""}`}>
                <input type="checkbox" checked={(f.specializations as string[]).includes(x)} onChange={() => toggle("specializations", x)} /> {t(`vw.spec.${x}`)}
              </label>
            ))}
          </fieldset>
          <TextArea label={t("vw.bio")} value={String(f.bio)} onChange={(e) => set("bio", e.target.value)} rows={3} maxLength={3000} />
        </Card>
        <Card title={t("vw.secServices")} subtitle={t("vw.secServicesSub")}>
          <div id="services" />
          <fieldset className="vw-chips">
            <legend>{t("vw.modes")}</legend>
            {MODES.map((x) => (
              <label key={x} className={`chip${(f.consultation_modes as string[]).includes(x) ? " is-on" : ""}`}>
                <input type="checkbox" checked={(f.consultation_modes as string[]).includes(x)} onChange={() => toggle("consultation_modes", x)} /> {t(`vw.mode.${x}`)}
              </label>
            ))}
          </fieldset>
          <div className="form-grid">
            <Field label={t("vw.feeOnline")} type="number" min={0} step="1" value={String(f.fee_online)} onChange={(e) => set("fee_online", e.target.value)} />
            <Field label={t("vw.feeVisit")} type="number" min={0} step="1" value={String(f.fee_visit)} onChange={(e) => set("fee_visit", e.target.value)} />
          </div>
          <Field label={t("vw.availability")} hint={t("vw.availabilityHint")} value={String(f.availability_note)} onChange={(e) => set("availability_note", e.target.value)} maxLength={300} />
          <Check label={t("vw.accepting")} checked={!!f.accepting_requests} onChange={(e) => set("accepting_requests", e.target.checked)} />
          <p className="muted small">{t("vw.feesNote")}</p>
        </Card>
        <div className="vw-form-actions">
          <Button type="submit" loading={busy === "save"}>{t("common.save")}</Button>
        </div>
      </form>
      <Card title={t("vw.history")} subtitle={t("vw.historySub")}>
        {!history.data?.length ? <p className="muted">{t("vw.noHistoryYet")}</p> : (
          <ol className="vw-timeline">
            {history.data.map((e) => (
              <li key={e.id}>
                <VetStatusBadge s={e.to_status} /> <small className="muted">{fmt.dateTime(e.created_at)}</small>
                {e.note && <p>{e.note}</p>}
              </li>
            ))}
          </ol>
        )}
      </Card>
      <Modal open={confirmSubmit} title={t("vw.submitTitle")} onClose={() => setConfirmSubmit(false)}>
        <p>{t("vw.submitBody")}</p>
        <div className="modal-actions">
          <Button variant="outline" onClick={() => setConfirmSubmit(false)}>{t("common.cancel")}</Button>
          <Button onClick={submit}>{t("vw.submitReview")}</Button>
        </div>
      </Modal>
    </>
  );
}

function DocSlot({ userId, label, hint, kind, accept = "application/pdf,image/jpeg,image/png,image/webp", doc, onChange, required }: {
  userId: number; label: string; hint: string; kind: string; accept?: string; doc: DocMeta | null | undefined; onChange: (d: DocMeta | null) => void; required?: boolean;
}) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const upload = async (file: File) => {
    setBusy(true);
    setErr(null);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("entity_type", "user");
      form.append("entity_id", String(userId));
      form.append("kind", kind);
      const d = await api<{ id: number; original_filename: string; content_type: string; url: string }>("/documents", { method: "POST", form });
      onChange({ id: d.id, filename: d.original_filename, content_type: d.content_type, url: d.url });
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };
  const view = async () => {
    if (!doc) return;
    try {
      window.open(await fetchBlobUrl(`/documents/${doc.id}/content`), "_blank", "noopener");
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <div className="vw-doc">
      <div>
        <strong>{label}{required && <span className="vw-req" aria-hidden> *</span>}</strong>
        <small className="muted">{hint}</small>
        {doc ? (
          <button type="button" className="vw-link small" onClick={view}><FileText size={14} aria-hidden /> {doc.filename}</button>
        ) : (
          <small className="muted">{t("vw.noFile")}</small>
        )}
      </div>
      <label className={`btn btn-outline btn-sm${busy ? " is-busy" : ""}`}>
        {busy ? <span className="spinner" aria-hidden /> : <UserRound size={14} aria-hidden />} {doc ? t("vw.replace") : t("vw.upload")}
        <input type="file" accept={accept} className="sr-only" disabled={busy} onChange={(e) => { const file = e.target.files?.[0]; if (file) upload(file); e.target.value = ""; }} />
      </label>
      {err ? <ErrorBox error={err} /> : null}
    </div>
  );
}

/* ------------------------------------------------------------------ farm owner: veterinarians */

export function FarmVetsPage() {
  const t = useT();
  const qc = useQueryClient();
  const { farm } = useFarm();
  const [tab, setTab] = useState<"connected" | "requests" | "find" | "history">("connected");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [revoke, setRevoke] = useState<VetLink | null>(null);
  const [reason, setReason] = useState("");
  const [invite, setInvite] = useState<{ vet?: VetProfile; identifier?: string } | null>(null);
  const key = ["farm-vets", farm?.id];
  const { data = [], isLoading, error, refetch } = useQuery({ queryKey: key, queryFn: () => get<VetLink[]>(`/farms/${farm!.id}/vets`), enabled: !!farm });
  const act = useMutation({
    mutationFn: ({ id, action, body }: { id: number; action: string; body?: object }) => post<VetLink>(`/farms/${farm!.id}/vets/${id}/${action}`, body || {}),
    onSuccess: (l) => {
      setErr(null);
      setMsg(t(`vw.ownerDone.${l.status}`, { name: l.vet?.full_name }));
      qc.invalidateQueries({ queryKey: key });
    },
    onError: setErr,
  });
  if (!farm) return <EmptyState icon="🏠" title={t("empty.farms")} />;
  const connected = data.filter((l) => l.status === "accepted");
  const pending = data.filter((l) => l.status === "pending");
  const history = data.filter((l) => !["pending", "accepted"].includes(l.status));
  const count = (n: number) => (n ? ` (${n})` : "");
  return (
    <>
      <PageHeader title={t("vw.ownerTitle")} subtitle={t("vw.ownerSub", { farm: farm.name })} actions={<Button size="sm" onClick={() => setInvite({ identifier: "" })}>{t("vw.inviteByContact")}</Button>} />
      <Tabs value={tab} onChange={(v) => { setTab(v); setMsg(null); setErr(null); }} tabs={[
        { id: "connected", label: t("vw.tab.connected") + count(connected.length) },
        { id: "requests", label: t("vw.tab.pending") + count(pending.length) },
        { id: "find", label: t("vw.tab.findVet") },
        { id: "history", label: t("vw.tab.history") },
      ]} />
      {msg && <Notice tone="success">{msg}</Notice>}
      {err ? <ErrorBox error={err} /> : null}
      {isLoading ? <Loading /> : error ? <ErrorBox error={error} onRetry={refetch} /> : (
        <>
          {tab === "connected" && <VetLinkList rows={connected} empty={t("vw.ownerNoVets")} render={(l) => (
            <>
              <Select label={t("vw.role")} value={l.vet_type} onChange={(e) => act.mutate({ id: l.id, action: "update", body: { vet_type: e.target.value } })} options={[{ value: "primary", label: t("vw.type.primary") }, { value: "consulting", label: t("vw.type.consulting") }]} />
              <Check label={t("vw.scope.clinical_records")} checked={l.scopes.includes("clinical_records")} onChange={(e) => act.mutate({ id: l.id, action: "update", body: { scopes: e.target.checked ? ["flock_data", "clinical_records"] : ["flock_data"] } })} />
              <Button size="sm" variant="ghost" onClick={() => { setRevoke(l); setReason(""); }}>{t("vw.removeAccess")}</Button>
            </>
          )} />}
          {tab === "requests" && <VetLinkList rows={pending} empty={t("vw.ownerNoPending")} render={(l) => l.initiated_by === "vet" ? (
            <>
              <Button size="sm" loading={act.isPending} onClick={() => act.mutate({ id: l.id, action: "accept" })}>{t("vw.accept")}</Button>
              <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate({ id: l.id, action: "decline" })}>{t("vw.decline")}</Button>
            </>
          ) : (
            <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate({ id: l.id, action: "cancel" })}>{t("vw.cancelInvite")}</Button>
          )} />}
          {tab === "find" && <VetSearch onInvite={(vet) => setInvite({ vet })} />}
          {tab === "history" && <VetLinkList rows={history} empty={t("vw.noHistory")} />}
        </>
      )}
      <Modal open={!!revoke} title={t("vw.revokeTitle", { name: revoke?.vet?.full_name })} onClose={() => setRevoke(null)}>
        <p>{t("vw.revokeBody")}</p>
        <TextArea label={t("vw.reason")} value={reason} onChange={(e) => setReason(e.target.value)} rows={2} maxLength={1000} required />
        <div className="modal-actions">
          <Button variant="outline" onClick={() => setRevoke(null)}>{t("common.cancel")}</Button>
          <Button variant="danger" disabled={reason.trim().length < 3} loading={act.isPending} onClick={() => { act.mutate({ id: revoke!.id, action: "revoke", body: { reason } }); setRevoke(null); }}>{t("vw.removeAccess")}</Button>
        </div>
      </Modal>
      <InviteModal state={invite} onClose={() => setInvite(null)} onDone={(name) => { setInvite(null); setTab("requests"); setMsg(t("vw.inviteSent", { name })); qc.invalidateQueries({ queryKey: key }); }} />
    </>
  );
}

function VetCardBody({ v }: { v: VetProfile }) {
  const t = useT();
  return (
    <div>
      <h3>
        {v.legal_name || v.full_name} <VetStatusBadge s={v.verification_status} />
      </h3>
      <small className="muted">
        {[v.qualification, v.experience_years != null ? t("vw.yearsExp", { n: v.experience_years }) : null, [v.district, v.state].filter(Boolean).join(", ")].filter(Boolean).join(" · ")}
      </small>
      {v.registration_number && <p className="small">{t("vw.regLine", { no: v.registration_number, council: v.registration_council || "—" })}</p>}
      {!!v.specializations?.length && <p className="small muted">{v.specializations.map((s) => t(`vw.spec.${s}`)).join(" · ")}</p>}
      {!!v.consultation_modes?.length && <p className="small">{v.consultation_modes.map((m) => t(`vw.mode.${m}`)).join(" · ")}{v.fee_online ? ` · ${t("vw.feeOnlineShort", { amt: fmt.money(v.fee_online) })}` : ""}{v.fee_visit ? ` · ${t("vw.feeVisitShort", { amt: fmt.money(v.fee_visit) })}` : ""}</p>}
      {(v.email || v.phone) && <p className="small">{[v.phone, v.email].filter(Boolean).join(" · ")}</p>}
    </div>
  );
}

function VetLinkList({ rows, empty, render }: { rows: VetLink[]; empty: string; render?: (l: VetLink) => ReactNode }) {
  const t = useT();
  if (!rows.length) return <Card><EmptyState icon="🩺" title={empty} /></Card>;
  return (
    <div className="vw-link-list">
      {rows.map((l) => (
        <Card key={l.id} className="vw-link-card">
          <div className="vw-link-main">
            <div>
              {l.vet && <VetCardBody v={l.vet} />}
              <p className="vw-link-meta">
                <Badge tone={l.vet_type === "primary" ? "good" : "neutral"}>{t(`vw.type.${l.vet_type}`)}</Badge>{" "}
                <Badge tone={l.status === "accepted" ? (l.in_force ? "good" : "warn") : l.status === "pending" ? "warn" : "neutral"}>
                  {l.status === "pending" ? t(l.initiated_by === "vet" ? "vw.pendingFromVet" : "vw.pendingInvite") : l.status === "accepted" && !l.in_force ? t("vw.notInForce") : t(`vw.link.${l.status}`)}
                </Badge>
              </p>
              {l.message && <p className="vw-quote">“{l.message}”</p>}
              {l.close_reason && <p className="muted small">{t("vw.reason")}: {l.close_reason}</p>}
            </div>
            {render && <div className="vw-link-actions">{render(l)}</div>}
          </div>
        </Card>
      ))}
    </div>
  );
}

function VetSearch({ onInvite }: { onInvite: (v: VetProfile) => void }) {
  const t = useT();
  const [q, setQ] = useState("");
  const [district, setDistrict] = useState("");
  const [args, setArgs] = useState<{ q: string; district: string } | null>({ q: "", district: "" });
  const { data, isFetching, error } = useQuery({
    queryKey: ["vet-search", args],
    queryFn: () => get<VetProfile[]>(`/vets/search?q=${encodeURIComponent(args!.q)}&district=${encodeURIComponent(args!.district)}`),
    enabled: !!args,
  });
  return (
    <Card title={t("vw.findVetTitle")} subtitle={t("vw.findVetSub")}>
      <form className="vw-search" role="search" onSubmit={(e) => { e.preventDefault(); setArgs({ q: q.trim(), district: district.trim() }); }}>
        <Field label={t("vw.vetSearchLabel")} value={q} onChange={(e) => setQ(e.target.value)} />
        <Field label={t("vw.district")} value={district} onChange={(e) => setDistrict(e.target.value)} />
        <Button type="submit"><Search size={16} aria-hidden /> {t("vw.search")}</Button>
      </form>
      {error ? <ErrorBox error={error} /> : null}
      {isFetching ? <Loading /> : !data?.length ? (
        <EmptyState icon="🩺" title={t("vw.noVetsFound")} body={t("vw.noVetsFoundBody")} />
      ) : (
        <ul className="vw-results">
          {data.map((v) => (
            <li key={v.user_id}>
              <VetCardBody v={v} />
              <Button size="sm" variant="outline" onClick={() => onInvite(v)}>{t("vw.invite")}</Button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function InviteModal({ state, onClose, onDone }: { state: { vet?: VetProfile; identifier?: string } | null; onClose: () => void; onDone: (name: string) => void }) {
  const t = useT();
  const { farm } = useFarm();
  const [f, setF] = useState({ identifier: "", vet_type: "consulting", clinical: true, starts_on: "", ends_on: "", message: "" });
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (state) {
      setF({ identifier: state.identifier || "", vet_type: "consulting", clinical: true, starts_on: "", ends_on: "", message: "" });
      setErr(null);
    }
  }, [state]);
  const send = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const l = await post<VetLink>(`/farms/${farm!.id}/vets/invite`, {
        vet_user_id: state?.vet?.user_id ?? null, identifier: state?.vet ? null : f.identifier.trim(), vet_type: f.vet_type,
        scopes: f.clinical ? ["flock_data", "clinical_records"] : ["flock_data"], starts_on: f.starts_on || null, ends_on: f.ends_on || null,
        message: f.message.trim() || null,
      });
      onDone(l.vet?.full_name || "");
    } catch (e2) {
      setErr(e2);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open={!!state} title={state?.vet ? t("vw.inviteTitle", { name: state.vet.legal_name || state.vet.full_name }) : t("vw.inviteByContact")} onClose={onClose}>
      <form onSubmit={send}>
        {!state?.vet && <Field label={t("vw.vetContact")} hint={t("vw.vetContactHint")} value={f.identifier} onChange={(e) => setF({ ...f, identifier: e.target.value })} required />}
        <Select label={t("vw.role")} value={f.vet_type} onChange={(e) => setF({ ...f, vet_type: e.target.value })} options={[{ value: "consulting", label: t("vw.type.consulting") }, { value: "primary", label: t("vw.type.primary") }]} hint={t("vw.roleHint")} />
        <Check label={t("vw.allowClinical")} checked={f.clinical} onChange={(e) => setF({ ...f, clinical: e.target.checked })} />
        <p className="muted small">{t("vw.scopeNote")}</p>
        <div className="form-grid">
          <Field label={t("vw.startsOn")} type="date" value={f.starts_on} onChange={(e) => setF({ ...f, starts_on: e.target.value })} />
          <Field label={t("vw.endsOn")} type="date" value={f.ends_on} min={f.starts_on || undefined} onChange={(e) => setF({ ...f, ends_on: e.target.value })} />
        </div>
        <TextArea label={t("vw.messageLabel")} value={f.message} onChange={(e) => setF({ ...f, message: e.target.value })} rows={2} maxLength={1000} />
        {err ? <ErrorBox error={err} /> : null}
        <div className="modal-actions">
          <Button type="button" variant="outline" onClick={onClose}>{t("common.cancel")}</Button>
          <Button type="submit" loading={busy}>{t("vw.sendInvite")}</Button>
        </div>
      </form>
    </Modal>
  );
}
