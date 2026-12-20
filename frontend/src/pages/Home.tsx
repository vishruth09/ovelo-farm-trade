import type React from "react";
import { useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge, Button, Card, DataTag, EmptyState, ErrorBox, LinkButton, Loading, PageHeader, PriorityBadge, Stat } from "../components/ui";
import { useEnumLabel, useT } from "../i18n";
import { get, post } from "../lib/api";
import { isFarmUser, useAuth } from "../lib/auth";
import { farmCaps, useFarm } from "../lib/farm";
import { fmt } from "../lib/format";
import { WorkerHome } from "./WorkerDashboard";
import { BatchCountdown, KpiPreview, ListForSaleButton, OwnerExtraCards, SetupChecklist, type Outlook } from "./OwnerExtras";
import { HiringCard } from "./Jobs";
import { RoleGreeting, RoleMeta } from "../components/RoleBadge";
import { QuickActions } from "../components/QuickActions";
import { BrandLogo } from "../components/Brand";
import { Bell, Bird, Briefcase, ClipboardList, Droplets, UserRound, HeartPulse, IndianRupee, ListChecks, Radio, Stethoscope, Users, Wheat, Wrench } from "lucide-react";

/** "Good evening, Ravi 👋" with today's date below. */
function DashHead({ date, action }: { date?: string; action?: React.ReactNode }) {
  const t = useT();
  const today = new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  return (
    <div className="dash-head">
      <div>
        <RoleGreeting />
        <p className="greet-date">{date ? `${today} · ${t("dash.question")}` : today}</p>
        <RoleMeta />
      </div>
      {action}
    </div>
  );
}

interface Dashboard {
  empty: boolean;
  date: string;
  farms: { id: number; name: string; role: string }[];
  actual: {
    farms: number; sheds: number; active_batches: number; live_birds: number; mortality_today: number; mortality_7d: number;
    feed_today_kg: string; water_today_litres: string | null; water_issues_today: number; open_health_issues: number;
    vet_followups_due: number; maintenance_open: number; sensors_active: number; sensors_reporting: number;
    tasks_today: Record<string, number>; alerts_open: Record<string, number>;
  };
  finance?: { data_category: string; period: string; revenue: string; expenses: string; profit: string } | null;
  attention: { id: number; category: string; priority: string; title: string; message?: string; last_seen_at: string; occurrences: number }[];
  sheds: {
    farm_id: number; shed_id: number; shed_name: string; capacity: number;
    batch: null | { id: number; code: string; type: string; age_days: number; live_birds: number; mortality_today: number; mortality_pct: string; feed_today_kg: string; avg_weight_kg: string | null; fcr: string | null; fcr_basis: string | null; expected_end_date: string | null; chicks_placed: number; outlook: Outlook };
    environment: null | { temperature_c: string | null; humidity_pct: string | null; measured_at: string; source: string };
  }[];
  forecast: { id: number; title: string; body: string; category: string; batch_id: number | null; generated_at: string }[];
}

export function HomePage() {
  const { user, hasRole } = useAuth();
  const { farm, farms, loading } = useFarm();
  if (loading) return <Loading />;
  if (!isFarmUser(user)) {
    if (hasRole("admin")) return <Navigate to="/admin" replace />;
    if (hasRole("seller") && !hasRole("buyer")) return <Navigate to="/seller" replace />;
    return <Navigate to="/market" replace />;
  }
  if (farms.length && !farm) return <Loading />; // the selected farm is picked one render after the list arrives
  const caps = farmCaps(farm);
  if (farm && caps.worker) return <WorkerHome />;
  if (farm && caps.vet && !caps.manage) return <VetHome />;
  if (!farms.length && hasRole("worker") && !hasRole("farm_owner") && !hasRole("farm_manager")) return <WorkerWaiting />;
  if (!farms.length && hasRole("veterinarian") && !hasRole("farm_owner")) return <VetHome />;
  return <OwnerDashboard />;
}

function OwnerDashboard() {
  const t = useT();
  const label = useEnumLabel();
  const { farm } = useFarm();
  const caps = farmCaps(farm);
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["dashboard"], queryFn: () => get<Dashboard>("/dashboard"), refetchInterval: 120_000 });
  const { data: att } = useQuery({
    queryKey: ["dash-attendance", farm?.id],
    queryFn: () => get<{ summary: Record<string, number>; workers: unknown[] }>(`/farms/${farm!.id}/dashboard/attendance`),
    enabled: !!farm && caps.manage,
  });
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={refetch} />;
  if (!data || data.empty)
    return (
      <>
        <DashHead />
        <SetupChecklist farmId={null} />
        <KpiPreview />
      </>
    );
  const a = data.actual;
  const alertsOpen = Object.values(a.alerts_open).reduce((x, y) => x + y, 0);
  const tasksOpen = (a.tasks_today.pending || 0) + (a.tasks_today.in_progress || 0);
  return (
    <>
      <DashHead date={data.date} />

      <SetupChecklist farmId={farm?.id ?? null} />

      {a.active_batches > 0 && (
        <section className="dash-section" aria-labelledby="glance-h">
          <h2 id="glance-h" className="section-title">{t("dash.glance")} <DataTag kind="actual" /></h2>
          <p className="section-sub">{t("dash.glanceSub")}</p>
          <div className="stats stats-5">
            <Stat icon={Bird} label={t("stat.liveBirds")} value={fmt.int(a.live_birds)} hint={t("stat.inBatches", { n: a.active_batches })} to="/farm" />
            <Stat icon={HeartPulse} label={t("stat.mortalityToday")} value={fmt.int(a.mortality_today)} hint={t("stat.last7", { n: fmt.int(a.mortality_7d) })} tone={a.mortality_today > 0 ? "warn" : undefined} to="/record" />
            <Stat icon={Wheat} label={t("stat.feedToday")} value={fmt.kg(a.feed_today_kg)} hint={t("stat.feedHint")} />
            {data.finance ? (
              <Stat icon={IndianRupee} label={t("stat.revenueMonth")} value={fmt.money0(data.finance.revenue)} hint={t("stat.profitHint", { v: fmt.money0(data.finance.profit) })} to="/finance" />
            ) : (
              <Stat icon={Bell} label={t("stat.openAlerts")} value={fmt.int(alertsOpen)} tone={a.alerts_open.critical || a.alerts_open.high ? "bad" : undefined} to="/alerts" />
            )}
            <Stat
              icon={Users}
              label={t("stat.staffPresent")}
              value={att ? `${(att.summary.present || 0) + (att.summary.half_day || 0)}/${att.workers.length}` : "—"}
              hint={att ? (att.workers.length ? t("stat.staffHint", { n: att.summary.not_marked || 0 }) : t("stat.noStaff")) : undefined}
              to="/workers"
            />
          </div>
        </section>
      )}

      <QuickActions
        actions={[
          ...(caps.ops ? [{ key: "record", primary: true, icon: ClipboardList, label: t("qa.recordEntry"), hint: t("qa.recordEntryHint"), to: "/record" }] : []),
          ...(caps.manage ? [{ key: "task", icon: ListChecks, label: t("task.add"), hint: t("qa.addTaskHint"), to: "/tasks?new=1" }] : []),
          ...(caps.manage ? [{ key: "attendance", icon: Users, label: t("attendance.mark"), hint: t("qa.attendanceHint"), to: "/workers" }] : []),
          ...(caps.ops ? [{ key: "issue", icon: Wrench, label: t("maint.report"), hint: t("qa.maintHint"), to: "/maintenance?new=1" }] : []),
          ...(caps.finance ? [{ key: "finance", icon: IndianRupee, label: t("qa.money"), hint: t("qa.moneyHint"), to: "/finance" }] : []),
        ]}
      />

      <Card title={t("dash.attention")} subtitle={t("dash.attentionSub")} tag={<Badge tone={data.attention.length ? "bad" : "good"}>{data.attention.length}</Badge>} actions={<LinkButton to="/alerts" variant="ghost">{t("common.viewAll")}</LinkButton>}>
        {data.attention.length === 0 ? (
          <EmptyState icon="✅" title={t("empty.alerts")} body={t("empty.alertsBody")} />
        ) : (
          <ul className="attention-list">
            {data.attention.slice(0, 8).map((x) => (
              <li key={x.id} className={`attention prio-border-${x.priority}`}>
                <PriorityBadge p={x.priority} />
                <div>
                  <strong>{x.title}</strong>
                  <small className="muted">
                    {label(x.category)} · {fmt.ago(x.last_seen_at)}
                    {x.occurrences > 1 ? ` · ×${x.occurrences}` : ""}
                  </small>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {a.active_batches === 0 ? (
        <KpiPreview />
      ) : (
        <section aria-labelledby="today-h" className="dash-section">
          <h2 id="today-h" className="section-title">
            {t("dash.otherChecks")} <DataTag kind="actual" />
          </h2>
          <p className="section-sub">{t("dash.otherChecksSub")}</p>
          <div className={`stats ${data.finance ? "stats-6" : "stats-5"}`}>
            <Stat icon={Droplets} label={t("stat.waterToday")} value={a.water_today_litres === null ? "—" : `${fmt.int(a.water_today_litres)} L`} hint={a.water_issues_today ? t("stat.waterIssues", { n: a.water_issues_today }) : undefined} tone={a.water_issues_today ? "bad" : undefined} />
            {data.finance && <Stat icon={Bell} label={t("stat.openAlerts")} value={fmt.int(alertsOpen)} tone={a.alerts_open.critical || a.alerts_open.high ? "bad" : undefined} to="/alerts" />}
            <Stat icon={ListChecks} label={t("stat.tasksOpen")} value={fmt.int(tasksOpen)} hint={t("stat.tasksDone", { n: (a.tasks_today.completed || 0) + (a.tasks_today.verified || 0) })} to="/tasks" />
            <Stat icon={Stethoscope} label={t("stat.health")} value={fmt.int(a.open_health_issues)} hint={a.vet_followups_due ? t("stat.followups", { n: a.vet_followups_due }) : undefined} tone={a.open_health_issues ? "warn" : undefined} to="/health" />
            <Stat icon={Wrench} label={t("stat.maintenance")} value={fmt.int(a.maintenance_open)} to="/maintenance" />
            <Stat icon={Radio} label={t("stat.sensors")} value={a.sensors_active ? `${a.sensors_reporting}/${a.sensors_active}` : "—"} hint={a.sensors_active ? t("stat.reporting") : t("empty.sensorsShort")} to="/sensors" />
          </div>
        </section>
      )}

      <Card title={t("dash.sheds")} subtitle={t("dash.shedsSub")}>
        {data.sheds.length === 0 ? (
          <EmptyState icon="🏚️" title={t("empty.sheds")} body={t("empty.shedsNext")} action={<LinkButton to="/farm">{t("shed.add")}</LinkButton>} />
        ) : (
          <div className="shed-grid">
            {data.sheds.map((s) => (
              <article key={s.shed_id} className="shed-card">
                <header>
                  <h3>{s.shed_name}</h3>
                  {s.batch ? <Badge tone="good">{s.batch.code}</Badge> : <Badge>{t("shed.empty")}</Badge>}
                </header>
                {s.batch ? (
                  <dl className="kv">
                    <dt>{t("batch.age")}</dt>
                    <dd>{t("common.days", { n: s.batch.age_days })}</dd>
                    <dt>{t("stat.liveBirds")}</dt>
                    <dd>{fmt.int(s.batch.live_birds)}</dd>
                    <dt>{t("stat.mortalityToday")}</dt>
                    <dd>{fmt.int(s.batch.mortality_today)} ({fmt.pct(s.batch.mortality_pct)} {t("common.total")})</dd>
                    <dt>{t("stat.avgWeight")}</dt>
                    <dd>{fmt.kg(s.batch.avg_weight_kg)}</dd>
                    <dt>FCR</dt>
                    <dd>
                      {s.batch.fcr ? fmt.num(s.batch.fcr, 2) : "—"} {s.batch.fcr_basis && <DataTag kind={s.batch.fcr_basis} />}
                    </dd>
                    {s.environment && (
                      <>
                        <dt>{t("stat.environment")}</dt>
                        <dd>
                          {s.environment.temperature_c ? `${fmt.num(s.environment.temperature_c)}°C` : "—"} · {s.environment.humidity_pct ? `${fmt.num(s.environment.humidity_pct)}%` : "—"}{" "}
                          <small className="muted">{fmt.ago(s.environment.measured_at)}</small>
                        </dd>
                      </>
                    )}
                  </dl>
                ) : (
                  <p className="muted">{t("shed.noBatch")}</p>
                )}
                {s.batch?.outlook && <BatchCountdown outlook={s.batch.outlook} />}
                {s.batch && (
                  <div className="shed-actions">
                    <LinkButton to={`/batches/${s.batch.id}`} variant="ghost">{t("common.details")}</LinkButton>
                    {caps.owner && s.farm_id === farm?.id && <ListForSaleButton batch={{ id: s.batch.id, code: s.batch.code, live_birds: s.batch.live_birds, age_days: s.batch.age_days, avg_weight_kg: s.batch.avg_weight_kg }} shedName={s.shed_name} />}
                  </div>
                )}
              </article>
            ))}
          </div>
        )}
      </Card>

      <div className="dash-grid cols-2">
        {data.finance && (
          <Card title={t("dash.finance")} subtitle={t("dash.financeSub")} tag={<DataTag kind="actual" />} actions={<LinkButton to="/finance" variant="ghost">{t("common.viewAll")}</LinkButton>}>
            <div className="stats stats-3">
              <Stat label={t("fin.revenue")} value={fmt.money0(data.finance.revenue)} />
              <Stat label={t("fin.expenses")} value={fmt.money0(data.finance.expenses)} />
              <Stat label={t("fin.profit")} value={fmt.money0(data.finance.profit)} tone={Number(data.finance.profit) < 0 ? "bad" : "good"} />
            </div>
          </Card>
        )}
        <Card title={t("dash.forecast")} subtitle={t("dash.forecastSub")} tag={<DataTag kind="forecast" />}>
          {data.forecast.length === 0 ? (
            <EmptyState icon="🔮" title={t("dash.noForecastTitle")} body={t("dash.noForecast")} />
          ) : (
            <ul className="plain-list">
              {data.forecast.map((f) => (
                <li key={f.id}>
                  <strong>{f.title}</strong> <DataTag kind={f.category} />
                  <p className="muted small">{f.body}</p>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <OwnerExtraCards>{farm && caps.manage && <HiringCard farmId={farm.id} />}</OwnerExtraCards>
    </>
  );
}

/* ------------------------------------------------------------------ worker: extremely simple */

/** A worker who signed up but has not been added to a farm yet. */
function WorkerWaiting() {
  const t = useT();
  const { user } = useAuth();
  const qc = useQueryClient();
  const [checking, setChecking] = useState(false);
  const contact = user?.email || user?.phone || "";
  const check = async () => {
    setChecking(true);
    try {
      await qc.invalidateQueries({ queryKey: ["farms"] });
    } finally {
      setChecking(false);
    }
  };
  return (
    <>
      <BrandLogo height={44} className="wait-logo" />
      <PageHeader title={t("workerWait.title")} subtitle={t("workerWait.sub")} />
      <Card>
        <ol className="wait-steps">
          <li>{t("workerWait.step1")}{contact && <strong className="wait-contact">{contact}</strong>}</li>
          <li>{t("workerWait.step2")}</li>
          <li>{t("workerWait.step3")}</li>
        </ol>
        <Button size="lg" variant="secondary" loading={checking} onClick={check}>{t("workerWait.check")}</Button>
      </Card>
      <Card className="find-work-card">
        <p>{t("workerWait.orFind")}</p>
        <LinkButton to="/jobs" size="xl"><Briefcase size={22} strokeWidth={2} aria-hidden /> {t("workerWait.findWork")}</LinkButton>
        <p className="muted find-work-profile">
          <UserRound size={18} aria-hidden /> <Link to="/jobs/profile">{t("workerWait.profile")}</Link>
        </p>
      </Card>
    </>
  );
}

/* ------------------------------------------------------------------ veterinarian */

interface VetDash {
  empty: boolean;
  farms: { id: number; name: string }[];
  batches: { id: number; farm_id: number; code: string; shed: string; age_days: number; live_birds: number; mortality_today: number; mortality_7d: number; mortality_pct: string }[];
  open_health: { id: number; farm_id: number; shed: string; observed_on: string; severity: string; status: string; observations: string; symptoms: string | null }[];
  followups: { id: number; farm_id: number; follow_up_date: string; overdue: boolean; findings: string }[];
}

function VetHome() {
  const t = useT();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["vet-dashboard"], queryFn: () => get<VetDash>("/dashboard/veterinarian") });
  const farmName = (id: number) => data?.farms.find((f) => f.id === id)?.name || "";
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={refetch} />;
  if (!data || data.empty)
    return (
      <>
        <PageHeader title={t("vet.title")} />
        <EmptyState icon="🩺" title={t("empty.vetFarms")} body={t("empty.vetFarmsBody")} action={<LinkButton to="/profile">{t("vet.requestVerification")}</LinkButton>} />
      </>
    );
  return (
    <>
      <PageHeader title={t("vet.title")} subtitle={t("vet.subtitle", { n: data.farms.length })} actions={<LinkButton to="/health?new=vet">{t("vet.addVisit")}</LinkButton>} />
      <div className="grid-2">
        <Card title={t("vet.openHealth")}>
          {data.open_health.length === 0 ? (
            <EmptyState icon="✅" title={t("empty.health")} />
          ) : (
            <ul className="plain-list">
              {data.open_health.map((h) => (
                <li key={h.id}>
                  <PriorityBadge p={h.severity} /> <strong>{farmName(h.farm_id)} · {h.shed}</strong> — {h.observations}
                  <small className="muted"> ({fmt.date(h.observed_on)})</small>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title={t("vet.followups")}>
          {data.followups.length === 0 ? (
            <EmptyState icon="📅" title={t("empty.followups")} />
          ) : (
            <ul className="plain-list">
              {data.followups.map((f) => (
                <li key={f.id}>
                  {f.overdue ? <Badge tone="bad">{t("common.overdue")}</Badge> : <Badge tone="warn">{fmt.date(f.follow_up_date)}</Badge>} <strong>{farmName(f.farm_id)}</strong> — {f.findings}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      <Card title={t("vet.batches")} tag={<DataTag kind="actual" />}>
        {data.batches.length === 0 ? (
          <EmptyState icon="🐣" title={t("empty.batches")} />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>{t("nav.farm")}</th>
                  <th>{t("batch.code")}</th>
                  <th className="num">{t("batch.age")}</th>
                  <th className="num">{t("stat.liveBirds")}</th>
                  <th className="num">{t("stat.mortalityToday")}</th>
                  <th className="num">{t("stat.mortality7d")}</th>
                  <th className="num">{t("stat.mortalityPct")}</th>
                </tr>
              </thead>
              <tbody>
                {data.batches.map((b) => (
                  <tr key={b.id}>
                    <td data-label={t("nav.farm")}>{farmName(b.farm_id)} · {b.shed}</td>
                    <td data-label={t("batch.code")}>{b.code}</td>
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

export function useAckAlert() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action }: { id: number; action: "acknowledge" | "resolve" }) => post(`/alerts/${id}/${action}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["alerts"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}
