/**
 * Farm jobs marketplace.
 * Worker side: Find work (list + filters), job details + apply, My applications, Invites, Work profile.
 * Owner side: Hiring (openings, applicants, shortlist / accept / reject), Find workers + invite, dashboard card.
 * Every rule (who may hire, one farm per worker, phone hidden until shortlisted, daily apply limit) lives on the
 * server; this file only shows what the API returns.
 */
import { useEffect, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BedDouble, Briefcase, CalendarDays, Mail, MapPin, Phone, Search, UserPlus, Users, UtensilsCrossed,
} from "lucide-react";
import {
  Badge, Button, Card, Check, EmptyState, ErrorBox, Field, LinkButton, Loading, Modal, Notice, PageHeader, Select,
  StatusBadge, Tabs, TextArea,
} from "../components/ui";
import { useEnumLabel, useT } from "../i18n";
import { ApiError, del, get, patch, post, put, qs } from "../lib/api";
import { useAuth } from "../lib/auth";
import { farmCaps, useFarm, useSheds } from "../lib/farm";
import { fmt } from "../lib/format";

export const JOB_FARM_TYPES = ["broiler", "layer", "breeder", "hatchery", "country_chicken", "mixed", "other"] as const;
export const JOB_SKILLS = ["feeding", "watering", "vaccination", "medicine", "cleaning", "egg_collection", "weighing",
  "brooding", "litter_management", "equipment_repair", "driver", "loading", "record_keeping"] as const;
const PAY_PERIODS = ["day", "week", "month"] as const;

export interface JobCardData {
  id: number;
  title: string;
  role: string;
  farm_name: string;
  owner_name: string | null;
  district: string | null;
  village: string | null;
  state: string | null;
  farm_type: string;
  pay_amount: string | null;
  pay_period: string;
  housing_provided: boolean;
  food_provided: boolean;
  start_date: string | null;
  positions_open: number;
  status: string;
  description: string | null;
  created_at: string;
  my_application: { id: number; status: string } | null;
  my_invite: { id: number; status: string } | null;
  already_member: boolean;
}

interface WorkerProfileData {
  user_id: number;
  full_name: string;
  exists: boolean;
  phone: string | null;
  email: string | null;
  contact_visible: boolean;
  district: string | null;
  village: string | null;
  state: string | null;
  experience_years: number | null;
  skills: string[];
  farm_types: string[];
  languages: string[];
  expected_pay: string | null;
  expected_pay_period: string;
  available_from: string | null;
  is_available: boolean;
  bio: string | null;
  voice_note_url: string | null;
}

interface MyRow {
  id: number;
  status: string;
  message: string | null;
  created_at: string;
  job: JobCardData;
}

const errText = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

function usePay() {
  const t = useT();
  return (amount: string | null, period: string) =>
    amount == null ? t("jobs.payAsk") : t(`jobs.payPer.${period}`, { amount: fmt.money0(amount) });
}

function place(j: { village: string | null; district: string | null; state?: string | null }) {
  return [j.village, j.district].filter(Boolean).join(", ");
}

/* ------------------------------------------------------------------ worker: shared bits */

/** Tabs across the worker's job screens. */
function JobsNav({ active }: { active: "find" | "apps" | "invites" | "profile" }) {
  const t = useT();
  const nav = useNavigate();
  const { data: invites } = useQuery({ queryKey: ["my-invites"], queryFn: () => get<MyRow[]>("/workers/me/invites") });
  const pending = (invites || []).filter((i) => i.status === "sent").length;
  const to = { find: "/jobs", apps: "/jobs/applications", invites: "/jobs/invites", profile: "/jobs/profile" } as const;
  return (
    <Tabs
      value={active}
      onChange={(v) => nav(to[v])}
      tabs={[
        { id: "find", label: t("jobs.tabFind") },
        { id: "apps", label: t("jobs.tabApps") },
        { id: "invites", label: pending ? `${t("jobs.tabInvites")} (${pending})` : t("jobs.tabInvites") },
        { id: "profile", label: t("jobs.tabProfile") },
      ]}
    />
  );
}

function JobBadges({ j }: { j: JobCardData }) {
  const t = useT();
  const label = useEnumLabel();
  return (
    <div className="job-badges">
      <Badge>{label(j.farm_type)}</Badge>
      {j.housing_provided && <Badge tone="good"><BedDouble size={14} aria-hidden /> {t("jobs.housing")}</Badge>}
      {j.food_provided && <Badge tone="good"><UtensilsCrossed size={14} aria-hidden /> {t("jobs.food")}</Badge>}
    </div>
  );
}

function MyStatus({ j }: { j: JobCardData }) {
  const t = useT();
  if (j.already_member) return <Badge tone="good">{t("jobs.youWorkHere")}</Badge>;
  if (j.my_application) return <StatusBadge s={j.my_application.status} />;
  if (j.my_invite?.status === "sent") return <Badge tone="warn">{t("jobs.invited")}</Badge>;
  return null;
}

function JobCard({ j }: { j: JobCardData }) {
  const t = useT();
  const pay = usePay();
  return (
    <li>
      <Link to={`/jobs/${j.id}`} className="job-card">
        <div className="job-card-head">
          <strong className="job-title">{j.title}</strong>
          <MyStatus j={j} />
        </div>
        <span className="job-farm">{j.farm_name}</span>
        {place(j) && <span className="muted job-line"><MapPin size={16} aria-hidden /> {place(j)}</span>}
        <span className="job-pay">{pay(j.pay_amount, j.pay_period)}</span>
        <JobBadges j={j} />
        <span className="muted job-meta">
          {j.start_date && <span><CalendarDays size={14} aria-hidden /> {t("jobs.starts", { date: fmt.date(j.start_date) })}</span>}
          <span><Users size={14} aria-hidden /> {t("jobs.positionsLeft", { n: j.positions_open })}</span>
        </span>
      </Link>
    </li>
  );
}

/* ------------------------------------------------------------------ worker: find work */

interface Filters {
  district: string;
  farm_type: string;
  min_pay: string;
  housing: boolean;
  food: boolean;
  q: string;
}
const NO_FILTERS: Filters = { district: "", farm_type: "", min_pay: "", housing: false, food: false, q: "" };

export function FindWorkPage() {
  const t = useT();
  const label = useEnumLabel();
  const [f, setF] = useState<Filters>(NO_FILTERS);
  const [applied, setApplied] = useState<Filters>(NO_FILTERS);
  const [page, setPage] = useState(1);
  const { data: profile } = useQuery({ queryKey: ["my-work-profile"], queryFn: () => get<WorkerProfileData>("/workers/me/profile") });
  useEffect(() => {
    // first visit: start from the worker's own district
    if (profile?.district && applied === NO_FILTERS) {
      const next = { ...NO_FILTERS, district: profile.district };
      setF(next);
      setApplied(next);
    }
  }, [profile?.district]); // eslint-disable-line react-hooks/exhaustive-deps
  const query = qs({
    district: applied.district || undefined, farm_type: applied.farm_type || undefined, min_pay: applied.min_pay || undefined,
    housing: applied.housing || undefined, food: applied.food || undefined, q: applied.q || undefined, page, limit: 20,
  });
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["jobs", query],
    queryFn: () => get<{ items: JobCardData[]; total: number; page: number; limit: number }>(`/jobs${query}`),
  });
  const run = (next: Filters) => {
    setF(next);
    setApplied(next);
    setPage(1);
  };
  const toggle = (k: "housing" | "food") => run({ ...f, [k]: !f[k] });
  const active = Object.entries(applied).some(([k, v]) => v !== NO_FILTERS[k as keyof Filters]);
  return (
    <>
      <PageHeader title={t("jobs.findTitle")} subtitle={t("jobs.findSub")} />
      <JobsNav active="find" />
      {profile && !profile.exists && (
        <Notice tone="info">
          {t("jobs.profilePrompt")} <Link to="/jobs/profile">{t("jobs.completeProfile")}</Link>
        </Notice>
      )}
      <form
        className="job-filters"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          run(f);
        }}
      >
        <div className="job-search">
          <Field label={t("jobs.search")} placeholder={t("jobs.searchPh")} value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
          <Field label={t("jobs.district")} value={f.district} onChange={(e) => setF({ ...f, district: e.target.value })} />
          <Button type="submit" size="lg"><Search size={18} aria-hidden /> {t("jobs.searchBtn")}</Button>
        </div>
        <div className="chip-row" aria-label={t("jobs.filters")}>
          <button type="button" className={`chip ${f.housing ? "on" : ""}`} aria-pressed={f.housing} onClick={() => toggle("housing")}>
            <BedDouble size={16} aria-hidden /> {t("jobs.housing")}
          </button>
          <button type="button" className={`chip ${f.food ? "on" : ""}`} aria-pressed={f.food} onClick={() => toggle("food")}>
            <UtensilsCrossed size={16} aria-hidden /> {t("jobs.food")}
          </button>
          {(["broiler", "layer", "breeder", "hatchery"] as const).map((ft) => (
            <button type="button" key={ft} className={`chip ${f.farm_type === ft ? "on" : ""}`} aria-pressed={f.farm_type === ft}
              onClick={() => run({ ...f, farm_type: f.farm_type === ft ? "" : ft })}>
              {label(ft)}
            </button>
          ))}
          {(["10000", "15000", "20000"] as const).map((p) => (
            <button type="button" key={p} className={`chip ${f.min_pay === p ? "on" : ""}`} aria-pressed={f.min_pay === p}
              onClick={() => run({ ...f, min_pay: f.min_pay === p ? "" : p })}>
              {t("jobs.minPay", { amount: fmt.money0(p) })}
            </button>
          ))}
          {active && <button type="button" className="chip ghost" onClick={() => run(NO_FILTERS)}>{t("jobs.clear")}</button>}
        </div>
      </form>
      {isLoading ? (
        <Loading />
      ) : error ? (
        <ErrorBox error={error} onRetry={refetch} />
      ) : !data || data.items.length === 0 ? (
        <Card>
          <EmptyState icon="🔍" title={active ? t("jobs.noneFiltered") : t("jobs.none")} body={t("jobs.noneBody")}
            action={active ? <Button variant="secondary" onClick={() => run(NO_FILTERS)}>{t("jobs.clear")}</Button> : undefined} />
        </Card>
      ) : (
        <>
          <p className="muted job-count">{t("jobs.count", { n: data.total })}</p>
          <ul className="job-list">{data.items.map((j) => <JobCard key={j.id} j={j} />)}</ul>
          {data.total > data.page * data.limit && (
            <Button variant="secondary" size="lg" onClick={() => setPage(page + 1)}>{t("jobs.more")}</Button>
          )}
          {page > 1 && <Button variant="ghost" onClick={() => setPage(page - 1)}>{t("jobs.prev")}</Button>}
        </>
      )}
    </>
  );
}

/* ------------------------------------------------------------------ worker: job details */

export function JobDetailPage() {
  const t = useT();
  const label = useEnumLabel();
  const pay = usePay();
  const { id } = useParams();
  const qc = useQueryClient();
  const nav = useNavigate();
  const { hasRole } = useAuth();
  const [message, setMessage] = useState("");
  const { data: j, isLoading, error, refetch } = useQuery({ queryKey: ["job", id], queryFn: () => get<JobCardData>(`/jobs/${id}`) });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["job", id] });
    qc.invalidateQueries({ queryKey: ["jobs"] });
    qc.invalidateQueries({ queryKey: ["my-applications"] });
    qc.invalidateQueries({ queryKey: ["my-invites"] });
    qc.invalidateQueries({ queryKey: ["farms"] });
  };
  const apply = useMutation({ mutationFn: () => post(`/jobs/${id}/apply`, { message: message.trim() || null }), onSuccess: refresh });
  const withdraw = useMutation({ mutationFn: (appId: number) => post(`/applications/${appId}/withdraw`), onSuccess: refresh });
  const answer = useMutation({
    mutationFn: ({ inviteId, d }: { inviteId: number; d: "accept" | "decline" }) => post<{ farm_id: number | null }>(`/invites/${inviteId}/${d}`),
    onSuccess: (r) => {
      refresh();
      if (r.farm_id) nav("/");
    },
  });
  if (isLoading) return <Loading />;
  if (error || !j) return <ErrorBox error={error} onRetry={refetch} />;
  const app = j.my_application;
  const invite = j.my_invite?.status === "sent" ? j.my_invite : null;
  const canApply = hasRole("worker") && !j.already_member && !app && j.status === "open";
  return (
    <>
      <PageHeader title={j.title} subtitle={j.farm_name} actions={<LinkButton to="/jobs" variant="ghost">{t("jobs.back")}</LinkButton>} />
      <Card>
        <dl className="job-facts">
          <div><dt>{t("jobs.pay")}</dt><dd className="job-pay">{pay(j.pay_amount, j.pay_period)}</dd></div>
          {place(j) && <div><dt>{t("jobs.where")}</dt><dd>{[j.village, j.district, j.state].filter(Boolean).join(", ")}</dd></div>}
          <div><dt>{t("jobs.farmType")}</dt><dd>{label(j.farm_type)}</dd></div>
          {j.owner_name && <div><dt>{t("jobs.owner")}</dt><dd>{j.owner_name}</dd></div>}
          <div><dt>{t("jobs.start")}</dt><dd>{j.start_date ? fmt.date(j.start_date) : t("jobs.startAsap")}</dd></div>
          <div><dt>{t("jobs.positions")}</dt><dd>{t("jobs.positionsLeft", { n: j.positions_open })}</dd></div>
        </dl>
        <JobBadges j={j} />
        {j.description && <p className="job-desc">{j.description}</p>}
      </Card>

      <Card title={t("jobs.yourStatus")}>
        {j.already_member ? (
          <Notice tone="success">{t("jobs.memberNote")}</Notice>
        ) : invite ? (
          <>
            <p>{t("jobs.inviteNote", { farm: j.farm_name })}</p>
            <div className="btn-row">
              <Button size="lg" loading={answer.isPending} onClick={() => answer.mutate({ inviteId: invite.id, d: "accept" })}>{t("jobs.acceptInvite")}</Button>
              <Button size="lg" variant="secondary" disabled={answer.isPending} onClick={() => answer.mutate({ inviteId: invite.id, d: "decline" })}>{t("jobs.decline")}</Button>
            </div>
            {answer.error && <p className="field-error" role="alert">{errText(answer.error)}</p>}
          </>
        ) : app ? (
          <>
            <p><StatusBadge s={app.status} /> <span className="muted">{t(`jobs.appHelp.${app.status}`)}</span></p>
            {(app.status === "applied" || app.status === "shortlisted") && (
              <Button variant="secondary" loading={withdraw.isPending} onClick={() => withdraw.mutate(app.id)}>{t("jobs.withdraw")}</Button>
            )}
          </>
        ) : canApply ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              apply.mutate();
            }}
          >
            <TextArea label={t("jobs.message")} hint={t("jobs.messageHint")} maxLength={1000} rows={3} value={message} onChange={(e) => setMessage(e.target.value)} />
            <Button type="submit" size="xl" loading={apply.isPending}><Briefcase size={20} aria-hidden /> {t("jobs.apply")}</Button>
            {apply.error && <p className="field-error" role="alert">{errText(apply.error)}</p>}
          </form>
        ) : !hasRole("worker") ? (
          <p className="muted">{t("jobs.workersOnly")}</p>
        ) : (
          <p className="muted">{t("jobs.closed")}</p>
        )}
      </Card>
    </>
  );
}

/* ------------------------------------------------------------------ worker: applications & invites */

export function MyApplicationsPage() {
  const t = useT();
  const qc = useQueryClient();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["my-applications"], queryFn: () => get<MyRow[]>("/workers/me/applications") });
  const withdraw = useMutation({
    mutationFn: (id: number) => post(`/applications/${id}/withdraw`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["my-applications"] }),
  });
  return (
    <>
      <PageHeader title={t("jobs.appsTitle")} />
      <JobsNav active="apps" />
      {isLoading ? <Loading /> : error ? <ErrorBox error={error} onRetry={refetch} /> : !data?.length ? (
        <Card><EmptyState icon="📄" title={t("jobs.noApps")} body={t("jobs.noAppsBody")} action={<LinkButton to="/jobs">{t("nav.findWork")}</LinkButton>} /></Card>
      ) : (
        <ul className="job-list">
          {data.map((r) => (
            <li key={r.id} className="job-row">
              <Link to={`/jobs/${r.job.id}`} className="job-row-main">
                <strong>{r.job.title}</strong>
                <span className="muted">{r.job.farm_name}{place(r.job) ? ` · ${place(r.job)}` : ""}</span>
                <small className="muted">{t("jobs.appliedOn", { date: fmt.date(r.created_at) })} · {t(`jobs.appHelp.${r.status}`)}</small>
              </Link>
              <div className="job-row-side">
                <StatusBadge s={r.status} />
                {(r.status === "applied" || r.status === "shortlisted") && (
                  <Button size="sm" variant="ghost" disabled={withdraw.isPending} onClick={() => withdraw.mutate(r.id)}>{t("jobs.withdraw")}</Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {withdraw.error && <p className="field-error" role="alert">{errText(withdraw.error)}</p>}
    </>
  );
}

export function InvitesPage() {
  const t = useT();
  const qc = useQueryClient();
  const nav = useNavigate();
  const pay = usePay();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["my-invites"], queryFn: () => get<MyRow[]>("/workers/me/invites") });
  const answer = useMutation({
    mutationFn: ({ id, d }: { id: number; d: "accept" | "decline" }) => post<{ farm_id: number | null }>(`/invites/${id}/${d}`),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["my-invites"] });
      qc.invalidateQueries({ queryKey: ["farms"] });
      if (r.farm_id) nav("/");
    },
  });
  return (
    <>
      <PageHeader title={t("jobs.invitesTitle")} />
      <JobsNav active="invites" />
      {isLoading ? <Loading /> : error ? <ErrorBox error={error} onRetry={refetch} /> : !data?.length ? (
        <Card><EmptyState icon="✉️" title={t("jobs.noInvites")} body={t("jobs.noInvitesBody")} action={<LinkButton to="/jobs/profile" variant="secondary">{t("jobs.completeProfile")}</LinkButton>} /></Card>
      ) : (
        <ul className="job-list">
          {data.map((r) => (
            <li key={r.id} className="job-row">
              <Link to={`/jobs/${r.job.id}`} className="job-row-main">
                <strong>{r.job.farm_name}</strong>
                <span>{r.job.title} · {pay(r.job.pay_amount, r.job.pay_period)}</span>
                {r.message && <span className="muted">“{r.message}”</span>}
              </Link>
              <div className="job-row-side">
                {r.status === "sent" ? (
                  <>
                    <Button loading={answer.isPending && answer.variables?.id === r.id && answer.variables.d === "accept"} disabled={answer.isPending} onClick={() => answer.mutate({ id: r.id, d: "accept" })}>{t("jobs.acceptInvite")}</Button>
                    <Button variant="ghost" disabled={answer.isPending} onClick={() => answer.mutate({ id: r.id, d: "decline" })}>{t("jobs.decline")}</Button>
                  </>
                ) : (
                  <StatusBadge s={r.status} />
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {answer.error && <p className="field-error" role="alert">{errText(answer.error)}</p>}
    </>
  );
}

/* ------------------------------------------------------------------ worker: profile */

function ChipPicker({ legend, options, value, onChange }: { legend: string; options: readonly string[]; value: string[]; onChange: (v: string[]) => void }) {
  const label = useEnumLabel();
  return (
    <fieldset className="chip-field">
      <legend>{legend}</legend>
      <div className="chip-row">
        {options.map((o) => {
          const on = value.includes(o);
          return (
            <button type="button" key={o} className={`chip ${on ? "on" : ""}`} aria-pressed={on} onClick={() => onChange(on ? value.filter((x) => x !== o) : [...value, o])}>
              {label(o)}
            </button>
          );
        })}
      </div>
    </fieldset>
  );
}

export function WorkerProfilePage() {
  const t = useT();
  const qc = useQueryClient();
  const { hasRole } = useAuth();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["my-work-profile"], queryFn: () => get<WorkerProfileData>("/workers/me/profile") });
  const [v, setV] = useState<WorkerProfileData | null>(null);
  const [langs, setLangs] = useState("");
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    if (data && !v) {
      setV(data);
      setLangs(data.languages.join(", "));
    }
  }, [data, v]);
  const save = useMutation({
    mutationFn: () =>
      put<WorkerProfileData>("/workers/me/profile", {
        district: v!.district || null, village: v!.village || null, state: v!.state || null,
        experience_years: v!.experience_years === null || (v!.experience_years as unknown) === "" ? null : Number(v!.experience_years),
        skills: v!.skills, farm_types: v!.farm_types, languages: langs.split(",").map((x) => x.trim()).filter(Boolean),
        expected_pay: v!.expected_pay || null, expected_pay_period: v!.expected_pay_period, available_from: v!.available_from || null,
        is_available: v!.is_available, bio: v!.bio || null,
      }),
    onSuccess: (r) => {
      setV(r);
      setSaved(true);
      qc.setQueryData(["my-work-profile"], r);
      qc.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
  if (isLoading || (data && !v)) return <Loading />;
  if (error || !v) return <ErrorBox error={error} onRetry={refetch} />;
  if (!hasRole("worker")) return <Card><EmptyState title={t("jobs.workersOnly")} /></Card>;
  const set = (patchObj: Partial<WorkerProfileData>) => {
    setSaved(false);
    setV({ ...v, ...patchObj });
  };
  const fe = save.error instanceof ApiError ? save.error.fields || {} : {};
  return (
    <>
      <PageHeader title={t("jobs.profileTitle")} subtitle={t("jobs.profileSub")} />
      <JobsNav active="profile" />
      <form
        className="wd-form"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Card>
          <label className="switch-row">
            <input type="checkbox" role="switch" checked={v.is_available} onChange={(e) => set({ is_available: e.target.checked })} />
            <span>
              <strong>{t("jobs.available")}</strong>
              <small className="muted block">{v.is_available ? t("jobs.availableOn") : t("jobs.availableOff")}</small>
            </span>
          </label>
        </Card>
        <Card title={t("jobs.whereLive")}>
          <div className="grid-2">
            <Field label={t("jobs.village")} value={v.village || ""} onChange={(e) => set({ village: e.target.value })} autoComplete="address-level3" />
            <Field label={t("jobs.district")} value={v.district || ""} onChange={(e) => set({ district: e.target.value })} autoComplete="address-level2" />
            <Field label={t("jobs.state")} value={v.state || ""} onChange={(e) => set({ state: e.target.value })} autoComplete="address-level1" />
            <Field label={t("jobs.availableFrom")} type="date" value={v.available_from || ""} onChange={(e) => set({ available_from: e.target.value || null })} />
          </div>
        </Card>
        <Card title={t("jobs.yourWork")}>
          <Field label={t("jobs.experience")} type="number" inputMode="numeric" min={0} max={60} value={v.experience_years ?? ""} error={fe.experience_years}
            onChange={(e) => set({ experience_years: e.target.value === "" ? null : Number(e.target.value) })} />
          <ChipPicker legend={t("jobs.skills")} options={JOB_SKILLS} value={v.skills} onChange={(skills) => set({ skills })} />
          <ChipPicker legend={t("jobs.farmTypes")} options={JOB_FARM_TYPES.filter((x) => x !== "other")} value={v.farm_types} onChange={(farm_types) => set({ farm_types })} />
          <Field label={t("jobs.languages")} hint={t("jobs.languagesHint")} value={langs} onChange={(e) => { setSaved(false); setLangs(e.target.value); }} />
          <div className="grid-2">
            <Field label={t("jobs.expectedPay")} type="number" inputMode="numeric" min={0} value={v.expected_pay ?? ""} error={fe.expected_pay} onChange={(e) => set({ expected_pay: e.target.value || null })} />
            <Select label={t("jobs.per")} value={v.expected_pay_period} onChange={(e) => set({ expected_pay_period: e.target.value })}
              options={PAY_PERIODS.map((p) => ({ value: p, label: t(`jobs.period.${p}`) }))} />
          </div>
          <TextArea label={t("jobs.bio")} hint={t("jobs.bioHint")} maxLength={1000} rows={3} value={v.bio || ""} onChange={(e) => set({ bio: e.target.value })} />
          {/* TODO(voice-note): record a short voice intro (upload via /documents) and store its URL in voice_note_url. */}
        </Card>
        <p className="muted">{t("jobs.contactNote")}</p>
        <Button type="submit" size="xl" loading={save.isPending}>{t("common.save")}</Button>
        {saved && <Notice tone="success">{t("jobs.profileSaved")}</Notice>}
        {save.error && <p className="field-error" role="alert">{errText(save.error)}</p>}
      </form>
    </>
  );
}

/* ------------------------------------------------------------------ owner: hiring */

interface Opening {
  id: number;
  farm_id: number;
  title: string;
  role: string;
  positions: number;
  positions_open: number;
  shed_ids: number[];
  farm_type: string;
  pay_amount: string | null;
  pay_period: string;
  housing_provided: boolean;
  food_provided: boolean;
  start_date: string | null;
  district: string | null;
  village: string | null;
  state: string | null;
  description: string | null;
  status: string;
  created_at: string;
  applicants: Record<string, number>;
}

interface Applicant {
  id: number;
  status: string;
  message: string | null;
  created_at: string;
  worker: WorkerProfileData;
}

const OPEN_TONE: Record<string, string> = { open: "good", paused: "warn", filled: "neutral", closed: "neutral" };

export function HiringPage() {
  const t = useT();
  const { farm } = useFarm();
  const caps = farmCaps(farm);
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as "openings" | "find") || "openings";
  if (!farm) return <Card><EmptyState title={t("empty.farms")} action={<LinkButton to="/farms/new">{t("nav.createFarm")}</LinkButton>} /></Card>;
  if (!caps.manage) return <Card><EmptyState title={t("hire.noAccess")} /></Card>;
  return (
    <>
      <PageHeader title={t("hire.title")} subtitle={t("hire.sub", { farm: farm.name })} />
      <Tabs value={tab} onChange={(v) => setParams(v === "openings" ? {} : { tab: v })}
        tabs={[{ id: "openings", label: t("hire.tabOpenings") }, { id: "find", label: t("hire.tabFind") }]} />
      {tab === "openings" ? <Openings farmId={farm.id} /> : <FindWorkers farmId={farm.id} />}
    </>
  );
}

function Openings({ farmId }: { farmId: number }) {
  const t = useT();
  const pay = usePay();
  const label = useEnumLabel();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const selected = Number(params.get("opening")) || null;
  const [editing, setEditing] = useState<Opening | "new" | null>(null);
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["openings", farmId], queryFn: () => get<Opening[]>(`/farms/${farmId}/openings`) });
  const setStatus = useMutation({
    mutationFn: ({ o, status }: { o: Opening; status: string }) =>
      status === "closed" ? del(`/farms/${farmId}/openings/${o.id}`) : patch(`/farms/${farmId}/openings/${o.id}`, { status }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["openings", farmId] });
      qc.invalidateQueries({ queryKey: ["hiring-summary", farmId] });
    },
  });
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={refetch} />;
  const rows = data || [];
  const current = rows.find((o) => o.id === selected) || null;
  return (
    <>
      <div className="btn-row">
        <Button size="lg" onClick={() => setEditing("new")}><UserPlus size={18} aria-hidden /> {t("hire.post")}</Button>
      </div>
      {rows.length === 0 ? (
        <Card><EmptyState icon="👷" title={t("hire.noOpenings")} body={t("hire.noOpeningsBody")} action={<Button onClick={() => setEditing("new")}>{t("hire.post")}</Button>} /></Card>
      ) : (
        <ul className="job-list">
          {rows.map((o) => {
            const fresh = o.applicants.applied || 0;
            const total = Object.values(o.applicants).reduce((a, b) => a + b, 0);
            return (
              <li key={o.id} className={`job-row ${selected === o.id ? "selected" : ""}`}>
                <button type="button" className="job-row-main as-button" onClick={() => setParams(selected === o.id ? {} : { opening: String(o.id) })} aria-expanded={selected === o.id}>
                  <strong>{o.title}</strong>
                  <span className="muted">{pay(o.pay_amount, o.pay_period)} · {label(o.farm_type)} · {t("hire.filledOf", { hired: o.positions - o.positions_open, n: o.positions })}</span>
                  <small className="muted">{total ? t("hire.applicantsCount", { n: total }) : t("hire.noApplicantsYet")}</small>
                </button>
                <div className="job-row-side">
                  <Badge tone={OPEN_TONE[o.status]}>{label(o.status)}</Badge>
                  {fresh > 0 && <Badge tone="warn">{t("hire.newCount", { n: fresh })}</Badge>}
                </div>
                {selected === o.id && (
                  <div className="job-row-actions">
                    {o.status !== "closed" && <Button size="sm" variant="secondary" onClick={() => setEditing(o)}>{t("common.edit")}</Button>}
                    {o.status === "open" && <Button size="sm" variant="secondary" disabled={setStatus.isPending} onClick={() => setStatus.mutate({ o, status: "paused" })}>{t("hire.pause")}</Button>}
                    {o.status === "paused" && <Button size="sm" variant="secondary" disabled={setStatus.isPending} onClick={() => setStatus.mutate({ o, status: "open" })}>{t("hire.resume")}</Button>}
                    {o.status !== "closed" && <Button size="sm" variant="ghost" disabled={setStatus.isPending} onClick={() => setStatus.mutate({ o, status: "closed" })}>{t("hire.close")}</Button>}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {setStatus.error && <p className="field-error" role="alert">{errText(setStatus.error)}</p>}
      {current && <Applicants farmId={farmId} opening={current} />}
      {editing && <OpeningForm farmId={farmId} opening={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
    </>
  );
}

function OpeningForm({ farmId, opening, onClose }: { farmId: number; opening: Opening | null; onClose: () => void }) {
  const t = useT();
  const label = useEnumLabel();
  const qc = useQueryClient();
  const { data: sheds = [] } = useSheds(farmId);
  const [v, setV] = useState({
    title: opening?.title || "", positions: String(opening?.positions ?? 1), shed_ids: opening?.shed_ids || ([] as number[]),
    farm_type: opening?.farm_type || "", pay_amount: opening?.pay_amount || "", pay_period: opening?.pay_period || "month",
    housing_provided: opening?.housing_provided ?? false, food_provided: opening?.food_provided ?? false,
    start_date: opening?.start_date || "", village: opening?.village || "", district: opening?.district || "",
    description: opening?.description || "",
  });
  const [err, setErr] = useState<Record<string, string>>({});
  const save = useMutation({
    mutationFn: () => {
      const body = {
        title: v.title.trim(), positions: Number(v.positions), shed_ids: v.shed_ids, farm_type: v.farm_type || null,
        pay_amount: v.pay_amount === "" ? null : v.pay_amount, pay_period: v.pay_period, housing_provided: v.housing_provided,
        food_provided: v.food_provided, start_date: v.start_date || null, village: v.village.trim() || null,
        district: v.district.trim() || null, description: v.description.trim() || null,
      };
      return opening ? patch(`/farms/${farmId}/openings/${opening.id}`, body) : post(`/farms/${farmId}/openings`, body);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["openings", farmId] });
      qc.invalidateQueries({ queryKey: ["hiring-summary", farmId] });
      onClose();
    },
  });
  const submit = () => {
    const e: Record<string, string> = {};
    if (v.title.trim().length < 3) e.title = t("hire.errTitle");
    const n = Number(v.positions);
    if (!Number.isInteger(n) || n < 1 || n > 500) e.positions = t("hire.errPositions");
    if (v.pay_amount !== "" && Number(v.pay_amount) < 0) e.pay_amount = t("hire.errPay");
    setErr(e);
    if (!Object.keys(e).length) save.mutate();
  };
  const toggleShed = (id: number) => setV({ ...v, shed_ids: v.shed_ids.includes(id) ? v.shed_ids.filter((x) => x !== id) : [...v.shed_ids, id] });
  return (
    <Modal open title={opening ? t("hire.editTitle") : t("hire.newTitle")} onClose={onClose} wide>
      <form
        className="wd-form"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <Field label={t("hire.jobTitle")} placeholder={t("hire.jobTitlePh")} value={v.title} error={err.title} onChange={(e) => setV({ ...v, title: e.target.value })} required />
        <div className="grid-2">
          <Field label={t("hire.positions")} type="number" inputMode="numeric" min={1} max={500} value={v.positions} error={err.positions} onChange={(e) => setV({ ...v, positions: e.target.value })} />
          <Select label={t("jobs.farmType")} value={v.farm_type} placeholder={t("hire.farmTypeDefault")} onChange={(e) => setV({ ...v, farm_type: e.target.value })}
            options={JOB_FARM_TYPES.map((x) => ({ value: x, label: label(x) }))} />
          <Field label={t("jobs.pay")} type="number" inputMode="numeric" min={0} value={v.pay_amount} error={err.pay_amount} hint={t("hire.payHint")} onChange={(e) => setV({ ...v, pay_amount: e.target.value })} />
          <Select label={t("jobs.per")} value={v.pay_period} onChange={(e) => setV({ ...v, pay_period: e.target.value })} options={PAY_PERIODS.map((p) => ({ value: p, label: t(`jobs.period.${p}`) }))} />
        </div>
        <div className="chip-row">
          <Check label={t("jobs.housing")} checked={v.housing_provided} onChange={(e) => setV({ ...v, housing_provided: e.target.checked })} />
          <Check label={t("jobs.food")} checked={v.food_provided} onChange={(e) => setV({ ...v, food_provided: e.target.checked })} />
        </div>
        {sheds.length > 0 && (
          <fieldset className="chip-field">
            <legend>{t("hire.sheds")}</legend>
            <small className="muted">{t("hire.shedsHint")}</small>
            <div className="chip-row">
              {sheds.map((s) => (
                <button type="button" key={s.id} className={`chip ${v.shed_ids.includes(s.id) ? "on" : ""}`} aria-pressed={v.shed_ids.includes(s.id)} onClick={() => toggleShed(s.id)}>{s.name}</button>
              ))}
            </div>
          </fieldset>
        )}
        <div className="grid-2">
          <Field label={t("jobs.start")} type="date" value={v.start_date} onChange={(e) => setV({ ...v, start_date: e.target.value })} />
          <Field label={t("jobs.village")} hint={t("hire.placeHint")} value={v.village} onChange={(e) => setV({ ...v, village: e.target.value })} />
          <Field label={t("jobs.district")} value={v.district} onChange={(e) => setV({ ...v, district: e.target.value })} />
        </div>
        <TextArea label={t("hire.description")} hint={t("hire.descriptionHint")} rows={4} maxLength={3000} value={v.description} onChange={(e) => setV({ ...v, description: e.target.value })} />
        <p className="muted">{t("hire.publicNote")}</p>
        <div className="btn-row">
          <Button type="submit" size="lg" loading={save.isPending}>{opening ? t("common.save") : t("hire.publish")}</Button>
          <Button type="button" variant="ghost" onClick={onClose}>{t("common.cancel")}</Button>
        </div>
        {save.error && <p className="field-error" role="alert">{errText(save.error)}</p>}
      </form>
    </Modal>
  );
}

function WorkerSummary({ w, children }: { w: WorkerProfileData; children?: ReactNode }) {
  const t = useT();
  const label = useEnumLabel();
  return (
    <div className="applicant">
      <div className="applicant-head">
        <span className="avatar" aria-hidden>{w.full_name.split(/\s+/).map((p) => p[0]).slice(0, 2).join("").toUpperCase()}</span>
        <div>
          <strong>{w.full_name}</strong>
          <small className="muted block">
            {[w.village, w.district].filter(Boolean).join(", ") || t("hire.noPlace")}
            {w.experience_years != null && ` · ${t("hire.years", { n: w.experience_years })}`}
          </small>
        </div>
      </div>
      {(w.skills.length > 0 || w.farm_types.length > 0) && (
        <div className="job-badges">
          {w.farm_types.map((x) => <Badge key={x}>{label(x)}</Badge>)}
          {w.skills.map((x) => <Badge key={x} tone="neutral">{label(x)}</Badge>)}
        </div>
      )}
      {(w.languages.length > 0 || w.expected_pay) && (
        <small className="muted">
          {w.languages.length > 0 && t("hire.speaks", { langs: w.languages.join(", ") })}
          {w.languages.length > 0 && w.expected_pay && " · "}
          {w.expected_pay && t("hire.expects", { pay: t(`jobs.payPer.${w.expected_pay_period}`, { amount: fmt.money0(w.expected_pay) }) })}
        </small>
      )}
      {w.bio && <p className="applicant-bio">{w.bio}</p>}
      {w.contact_visible ? (
        <div className="contact-row">
          {w.phone && <a className="btn btn-secondary btn-sm" href={`tel:${w.phone}`}><Phone size={16} aria-hidden /> {w.phone}</a>}
          {w.email && <a className="btn btn-ghost btn-sm" href={`mailto:${w.email}`}><Mail size={16} aria-hidden /> {w.email}</a>}
        </div>
      ) : (
        <small className="muted">{t("hire.contactHidden")}</small>
      )}
      {children}
    </div>
  );
}

function Applicants({ farmId, opening }: { farmId: number; opening: Opening }) {
  const t = useT();
  const qc = useQueryClient();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["applicants", opening.id],
    queryFn: () => get<Applicant[]>(`/farms/${farmId}/openings/${opening.id}/applications`),
  });
  const decide = useMutation({
    mutationFn: ({ id, d }: { id: number; d: "shortlist" | "accept" | "reject" }) => post(`/applications/${id}/${d}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["applicants", opening.id] });
      qc.invalidateQueries({ queryKey: ["openings", farmId] });
      qc.invalidateQueries({ queryKey: ["hiring-summary", farmId] });
      qc.invalidateQueries({ queryKey: ["members", farmId] });
    },
  });
  const [confirm, setConfirm] = useState<Applicant | null>(null);
  return (
    <Card title={t("hire.applicantsFor", { title: opening.title })}>
      {isLoading ? <Loading /> : error ? <ErrorBox error={error} onRetry={refetch} /> : !data?.length ? (
        <EmptyState icon="📭" title={t("hire.noApplicants")} body={t("hire.noApplicantsBody")} />
      ) : (
        <ul className="applicant-list">
          {data.map((a) => (
            <li key={a.id}>
              <WorkerSummary w={a.worker}>
                {a.message && <p className="applicant-msg">“{a.message}”</p>}
                <div className="applicant-actions">
                  <StatusBadge s={a.status} />
                  {a.status === "applied" && <Button size="sm" variant="secondary" disabled={decide.isPending} onClick={() => decide.mutate({ id: a.id, d: "shortlist" })}>{t("hire.shortlist")}</Button>}
                  {(a.status === "applied" || a.status === "shortlisted") && (
                    <>
                      <Button size="sm" variant="success" disabled={decide.isPending || opening.positions_open < 1} onClick={() => setConfirm(a)}>{t("hire.accept")}</Button>
                      <Button size="sm" variant="ghost" disabled={decide.isPending} onClick={() => decide.mutate({ id: a.id, d: "reject" })}>{t("hire.reject")}</Button>
                    </>
                  )}
                </div>
              </WorkerSummary>
            </li>
          ))}
        </ul>
      )}
      {decide.error && <p className="field-error" role="alert">{errText(decide.error)}</p>}
      <Modal open={!!confirm} title={t("hire.confirmTitle")} onClose={() => setConfirm(null)}>
        {confirm && (
          <>
            <p>{t("hire.confirmBody", { name: confirm.worker.full_name, sheds: opening.shed_ids.length ? t("hire.confirmSheds", { n: opening.shed_ids.length }) : t("hire.confirmAllSheds") })}</p>
            <div className="btn-row">
              <Button size="lg" variant="success" loading={decide.isPending} onClick={() => decide.mutate({ id: confirm.id, d: "accept" }, { onSuccess: () => setConfirm(null) })}>{t("hire.acceptConfirm")}</Button>
              <Button variant="ghost" onClick={() => setConfirm(null)}>{t("common.cancel")}</Button>
            </div>
          </>
        )}
      </Modal>
    </Card>
  );
}

function FindWorkers({ farmId }: { farmId: number }) {
  const t = useT();
  const label = useEnumLabel();
  const qc = useQueryClient();
  const { farm } = useFarm();
  const [district, setDistrict] = useState(farm?.district || "");
  const [skill, setSkill] = useState("");
  const [farmType, setFarmType] = useState("");
  const [applied, setApplied] = useState({ district: farm?.district || "", skill: "", farmType: "" });
  const [inviting, setInviting] = useState<WorkerProfileData | null>(null);
  const [openingId, setOpeningId] = useState("");
  const [msg, setMsg] = useState("");
  const [sent, setSent] = useState<number[]>([]);
  const query = qs({ district: applied.district || undefined, skill: applied.skill || undefined, farm_type: applied.farmType || undefined, limit: 30 });
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["worker-search", query],
    queryFn: () => get<{ items: WorkerProfileData[]; total: number }>(`/workers/search${query}`),
  });
  const { data: openings = [] } = useQuery({ queryKey: ["openings", farmId], queryFn: () => get<Opening[]>(`/farms/${farmId}/openings`) });
  const openOnes = openings.filter((o) => o.status === "open" && o.positions_open > 0);
  const invite = useMutation({
    mutationFn: () => post(`/farms/${farmId}/openings/${openingId}/invite`, { worker_user_id: inviting!.user_id, message: msg.trim() || null }),
    onSuccess: () => {
      setSent([...sent, inviting!.user_id]);
      setInviting(null);
      setMsg("");
      qc.invalidateQueries({ queryKey: ["openings", farmId] });
    },
  });
  return (
    <>
      <form
        className="job-filters"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          setApplied({ district, skill, farmType });
        }}
      >
        <div className="job-search">
          <Field label={t("jobs.district")} value={district} onChange={(e) => setDistrict(e.target.value)} />
          <Select label={t("hire.skill")} value={skill} placeholder={t("hire.anySkill")} onChange={(e) => setSkill(e.target.value)} options={JOB_SKILLS.map((s) => ({ value: s, label: label(s) }))} />
          <Select label={t("jobs.farmType")} value={farmType} placeholder={t("hire.anyType")} onChange={(e) => setFarmType(e.target.value)}
            options={JOB_FARM_TYPES.filter((x) => x !== "other").map((s) => ({ value: s, label: label(s) }))} />
          <Button type="submit" size="lg"><Search size={18} aria-hidden /> {t("jobs.searchBtn")}</Button>
        </div>
      </form>
      {isLoading ? <Loading /> : error ? <ErrorBox error={error} onRetry={refetch} /> : !data?.items.length ? (
        <Card><EmptyState icon="🔍" title={t("hire.noWorkers")} body={t("hire.noWorkersBody")} /></Card>
      ) : (
        <ul className="applicant-list">
          {data.items.map((w) => (
            <li key={w.user_id}>
              <WorkerSummary w={w}>
                <div className="applicant-actions">
                  {sent.includes(w.user_id) ? (
                    <Badge tone="good">{t("hire.invited")}</Badge>
                  ) : (
                    <Button size="sm" disabled={!openOnes.length} onClick={() => { setInviting(w); setOpeningId(String(openOnes[0]?.id || "")); }}>
                      <UserPlus size={16} aria-hidden /> {t("hire.invite")}
                    </Button>
                  )}
                  {!openOnes.length && <small className="muted">{t("hire.inviteNeedsOpening")}</small>}
                </div>
              </WorkerSummary>
            </li>
          ))}
        </ul>
      )}
      <Modal open={!!inviting} title={t("hire.inviteTitle", { name: inviting?.full_name || "" })} onClose={() => setInviting(null)}>
        <form
          className="wd-form"
          onSubmit={(e) => {
            e.preventDefault();
            invite.mutate();
          }}
        >
          <Select label={t("hire.toJob")} value={openingId} onChange={(e) => setOpeningId(e.target.value)} options={openOnes.map((o) => ({ value: o.id, label: o.title }))} />
          <TextArea label={t("jobs.message")} rows={3} maxLength={1000} value={msg} onChange={(e) => setMsg(e.target.value)} />
          <div className="btn-row">
            <Button type="submit" size="lg" loading={invite.isPending} disabled={!openingId}>{t("hire.sendInvite")}</Button>
            <Button type="button" variant="ghost" onClick={() => setInviting(null)}>{t("common.cancel")}</Button>
          </div>
          {invite.error && <p className="field-error" role="alert">{errText(invite.error)}</p>}
        </form>
      </Modal>
    </>
  );
}

/* ------------------------------------------------------------------ owner dashboard card */

export function HiringCard({ farmId }: { farmId: number }) {
  const t = useT();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["hiring-summary", farmId],
    queryFn: () => get<{ open: number; new_applicants: number; openings: { id: number; title: string; status: string; positions_open: number; new_applicants: number }[] }>(`/farms/${farmId}/hiring/summary`),
  });
  return (
    <Card title={t("hire.cardTitle")} subtitle={t("hire.cardSub")} actions={<LinkButton to="/hiring" variant="ghost">{t("common.viewAll")}</LinkButton>}>
      {isLoading ? <Loading /> : error ? <ErrorBox error={error} onRetry={refetch} /> : !data || data.openings.length === 0 ? (
        <EmptyState icon="👷" title={t("hire.cardEmpty")} body={t("hire.cardEmptyBody")} action={<LinkButton to="/hiring" variant="secondary">{t("hire.post")}</LinkButton>} />
      ) : (
        <>
          <p className="att-summary">
            <Badge tone="good">{t("hire.openCount", { n: data.open })}</Badge>{" "}
            {data.new_applicants > 0 ? <Badge tone="warn">{t("hire.newApplicants", { n: data.new_applicants })}</Badge> : <Badge>{t("hire.noNew")}</Badge>}
          </p>
          <ul className="att-list">
            {data.openings.map((o) => (
              <li key={o.id}>
                <Link to={`/hiring?opening=${o.id}`}>
                  <strong>{o.title}</strong>
                  <small className="muted block">{t("jobs.positionsLeft", { n: o.positions_open })}</small>
                </Link>
                {o.new_applicants > 0 && <Badge tone="warn">{t("hire.newCount", { n: o.new_applicants })}</Badge>}
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}
