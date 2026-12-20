/** Extra Farm Owner dashboard cards. Each card loads on its own, with its own loading, error and empty state. */
import { useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { LineChart, type Point } from "../components/charts";
import { Bird, Check, ChevronDown, HeartPulse, Hourglass, IndianRupee, Plus, Tag, Wheat } from "lucide-react";
import { Badge, Button, Card, Collapse, DataTag, EmptyState, ErrorBox, LinkButton, Loading, Modal, SkeletonStat, StatusBadge } from "../components/ui";
import { Icon } from "../components/Icon";
import { useEnumLabel, useT } from "../i18n";
import { get, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { farmCaps, useFarm } from "../lib/farm";
import { fmt } from "../lib/format";
import type { Order } from "../lib/types";

/** Categorical series colours, assigned in fixed order by batch (oldest first), never cycled. */
/** Batch series colours, fixed order (Graphite & Lime chart system first, then distinct supporting hues). Lines also get a legend and point labels, so identity never depends on colour alone. */
export const SERIES = ["#0b5e2b", "#4a9e1f", "#64748b", "#2563eb", "#d97706", "#0e7490", "#9333ea", "#dc2626"];
const MAX_SERIES = SERIES.length;
const shortDate = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

/* ------------------------------------------------------------------ 1. setup checklist */

interface Setup {
  farm_id: number | null;
  farm_name: string | null;
  is_owner: boolean;
  can_manage: boolean;
  steps: { key: string; done: boolean; link: string }[];
  done: number;
  total: number;
  complete: boolean;
}

export function SetupChecklist({ farmId }: { farmId: number | null }) {
  const t = useT();
  const { hasRole } = useAuth();
  const [open, setOpen] = useState(true);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["dashboard-setup", farmId],
    queryFn: () => get<Setup>(`/dashboard/setup${farmId ? `?farm_id=${farmId}` : ""}`),
  });
  if (isLoading) return <Card title={t("setup.title")} className="setup-card"><Loading /></Card>;
  if (error) return <Card title={t("setup.title")} className="setup-card"><ErrorBox error={error} onRetry={refetch} /></Card>;
  if (!data || data.complete) return null;
  const canAct = (key: string) => (key === "farm" ? hasRole("farm_owner") || hasRole("admin") : key === "daily_entry" ? true : data.can_manage);
  const done = data.steps.filter((s) => s.done);
  const open_ = data.steps.filter((s) => !s.done);
  const [current, ...rest] = open_;
  const hasFarm = data.steps.find((s) => s.key === "farm")?.done ?? false;
  const num = (key: string) => data.steps.findIndex((s) => s.key === key) + 1;
  return (
    <Card
      title={t("setup.title")}
      subtitle={t("setup.sub")}
      tag={<span className="setup-pill">{t("setup.progress", { done: data.done, total: data.total })}</span>}
      className="setup-card"
      actions={
        <button type="button" className="setup-toggle" aria-expanded={open} aria-controls="setup-more" onClick={() => setOpen((o) => !o)}>
          {open ? t("setup.hideSteps") : t("setup.showSteps")} <ChevronDown size={16} strokeWidth={1.75} aria-hidden />
        </button>
      }
    >
      <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={data.total} aria-valuenow={data.done} aria-label={t("setup.title")}>
        <span style={{ width: `${(data.done / data.total) * 100}%` }} />
      </div>
      {done.length > 0 && (
        <Collapse open={open}>
          <ul className="setup-done-chips" aria-label={t("setup.doneSteps")}>
            {done.map((s) => (
              <li key={s.key} className="setup-chip">
                <Check size={14} strokeWidth={2.25} aria-hidden /> {t(`setup.short.${s.key}`)}
              </li>
            ))}
          </ul>
        </Collapse>
      )}
      {current && (
        <div className="setup-current">
          <div className="setup-current-text">
            <span className="setup-num" aria-hidden>{num(current.key)}</span>
            <span>
              <strong>{t(`setup.step.${current.key}`)}</strong>
              <small>{t(`setup.hint.${current.key}`)}</small>
            </span>
          </div>
          {canAct(current.key) ? (
            <LinkButton to={current.link}>{t(`setup.go.${current.key}`)}</LinkButton>
          ) : (
            <small className="muted">{t("setup.askOwner")}</small>
          )}
        </div>
      )}
      {rest.length > 0 && (
        <Collapse open={open} id="setup-more">
          <ul className="setup-rest">
            {rest.map((s) => (
              <li key={s.key}>
                <span className="setup-rest-label">
                  <span className="setup-num-muted" aria-hidden>{num(s.key)}</span>
                  {t(`setup.step.${s.key}`)}
                </span>
                {!hasFarm ? null : canAct(s.key) ? (
                  <LinkButton to={s.link} variant="ghost" size="sm">{t(`setup.go.${s.key}`)}</LinkButton>
                ) : (
                  <small>{t("setup.askOwner")}</small>
                )}
              </li>
            ))}
          </ul>
        </Collapse>
      )}
    </Card>
  );
}

/** Greyed KPI placeholders shown before the first batch: shows what will appear, with no invented numbers. */
export function KpiPreview() {
  const t = useT();
  return (
    <section className="preview" aria-label={t("preview.label")}>
      <p className="preview-label"><Hourglass size={16} strokeWidth={1.75} aria-hidden /> {t("preview.label")}</p>
      <div className="stats">
        <SkeletonStat label={t("stat.liveBirds")} icon={Bird} />
        <SkeletonStat label={t("stat.mortalityToday")} icon={HeartPulse} />
        <SkeletonStat label={t("stat.feedToday")} icon={Wheat} />
        <SkeletonStat label={t("preview.profit")} icon={IndianRupee} />
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ 2. batch countdown (inside shed cards) */

export interface Outlook {
  data_category: string;
  days_to_sale: number | null;
  growth_kg_per_day: string | null;
  projected_final_weight_kg: string | null;
  reason: string | null;
}

export function BatchCountdown({ outlook }: { outlook: Outlook }) {
  const t = useT();
  const d = outlook.days_to_sale;
  return (
    <div className="countdown">
      {d === null ? (
        <span className="muted small">{t("outlook.noSaleDate")}</span>
      ) : (
        <Badge tone={d < 0 ? "bad" : d <= 3 ? "warn" : "good"}>
          {d < 0 ? t("outlook.overdue", { n: -d }) : d === 0 ? t("outlook.saleToday") : t("outlook.daysLeft", { n: d })}
        </Badge>
      )}
      {d !== null && (
        <p className="small">
          {t("outlook.projected")}:{" "}
          {outlook.projected_final_weight_kg ? (
            <>
              <strong>{fmt.num(outlook.projected_final_weight_kg, 2)} kg</strong> <DataTag kind="estimated" />
              <br />
              <small className="muted">{t("outlook.growth", { g: fmt.num(Number(outlook.growth_kg_per_day) * 1000, 1) })}</small>
            </>
          ) : (
            <span className="muted">{t(`outlook.reason.${outlook.reason || "need_more_weights"}`)}</span>
          )}
        </p>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ 8a. list birds for sale */

export interface SaleBatch {
  id: number;
  code: string;
  live_birds: number;
  age_days: number;
  avg_weight_kg: string | null;
}

export function ListForSaleButton({ batch, shedName }: { batch: SaleBatch; shedName: string }) {
  const t = useT();
  const nav = useNavigate();
  const { farm } = useFarm();
  const { hasRole, refreshUser } = useAuth();
  const [ask, setAsk] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const go = () => {
    const p = new URLSearchParams({
      from_batch: String(batch.id),
      title: t("sale.listingTitle", { code: batch.code, shed: shedName }),
      qty: String(batch.live_birds),
      age: String(batch.age_days),
    });
    if (batch.avg_weight_kg) p.set("weight", batch.avg_weight_kg);
    if (farm?.district) p.set("district", farm.district);
    if (farm?.state) p.set("state", farm.state);
    nav(`/seller?${p.toString()}`);
  };
  const becomeSeller = async () => {
    setBusy(true);
    setErr(null);
    try {
      await post("/auth/me/roles", { role: "seller" });
      await refreshUser();
      go();
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };
  if (batch.live_birds <= 0) return null;
  return (
    <>
      <Button variant="secondary" onClick={() => (hasRole("seller") ? go() : setAsk(true))}><Tag size={18} strokeWidth={1.75} aria-hidden /> {t("sale.list")}</Button>
      <Modal open={ask} onClose={() => setAsk(false)} title={t("sale.becomeSellerTitle")}>
        <p>{t("sale.becomeSellerBody")}</p>
        <ErrorBox error={err} />
        <div className="row-actions">
          <Button size="lg" loading={busy} onClick={becomeSeller}>{t("sale.becomeSeller")}</Button>
          <Button variant="ghost" onClick={() => setAsk(false)}>{t("sale.notNow")}</Button>
        </div>
      </Modal>
    </>
  );
}

/* ------------------------------------------------------------------ 8b. recent marketplace orders */

export function RecentOrdersCard() {
  const t = useT();
  const { hasRole } = useAuth();
  const isSeller = hasRole("seller");
  const { data = [], isLoading, error, refetch } = useQuery({
    queryKey: ["orders", "seller", "recent"],
    queryFn: () => get<Order[]>("/orders?role=seller&limit=5"),
    enabled: isSeller,
  });
  return (
    <Card title={t("sale.recentOrders")} subtitle={t("sale.recentOrdersSub")} actions={isSeller ? <LinkButton to="/orders?role=seller" variant="ghost">{t("common.viewAll")}</LinkButton> : undefined}>
      {!isSeller ? (
        <EmptyState icon="🛒" title={t("sale.noSellerYet")} body={t("sale.noSellerYetBody")} />
      ) : isLoading ? (
        <Loading />
      ) : error ? (
        <ErrorBox error={error} onRetry={refetch} />
      ) : data.length === 0 ? (
        <EmptyState icon="🛒" title={t("empty.orders")} body={t("sale.noOrdersBody")} />
      ) : (
        <ul className="plain-list order-mini">
          {data.map((o) => (
            <li key={o.id}>
              <Link to={`/orders/${o.id}`} className="order-mini-row">
                <span>
                  <strong>{o.order_number}</strong>
                  <small className="muted"> · {o.items.map((i) => i.product_name).join(", ")} · {fmt.date(o.created_at)}</small>
                </span>
                <span className="order-mini-right">
                  <strong>{fmt.money0(o.total)}</strong> <StatusBadge s={o.status} />
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------ 3. profit per batch + 6-month trend */

interface ProfitData {
  batches: { batch_id: number; code: string; shed: string | null; status: string; revenue: string; expenses: string; profit: string; has_records: boolean }[];
  monthly: { month: string; revenue: string; expenses: string; profit: string | null }[];
  any_records: boolean;
}

export function ProfitCard({ farmId }: { farmId: number }) {
  const t = useT();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["dash-profit", farmId], queryFn: () => get<ProfitData>(`/farms/${farmId}/dashboard/profit`) });
  const monthLabel = (m: string) => new Date(`${m}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "2-digit" });
  const rows = data?.batches.filter((b) => b.has_records) || [];
  return (
    <Card title={t("profit.title")} subtitle={t("profit.sub")} tag={<DataTag kind="actual" />} actions={<LinkButton to="/finance" variant="ghost">{t("common.viewAll")}</LinkButton>}>
      {isLoading ? (
        <Loading />
      ) : error ? (
        <ErrorBox error={error} onRetry={refetch} />
      ) : !data?.any_records ? (
        <EmptyState icon="💰" title={t("profit.empty")} body={t("profit.emptyBody")} action={<LinkButton to="/finance">{t("profit.addRecord")}</LinkButton>} />
      ) : (
        <>
          <h3 className="sub-title">{t("profit.trend")}</h3>
          {data.monthly.some((m) => m.profit !== null) ? (
            <LineChart
              valueLabels
              ariaLabel={t("profit.trend")}
              series={[{ name: t("fin.profit"), color: "var(--c-primary)", points: data.monthly.map((m) => ({ label: monthLabel(m.month), value: m.profit === null ? null : Number(m.profit) })) }]}
            />
          ) : (
            <p className="muted small">{t("profit.noMonthly")}</p>
          )}
          <div className="table-wrap">
            <table className="table">
              <caption className="sr-only">{t("profit.perBatch")}</caption>
              <thead>
                <tr>
                  <th>{t("batch.code")}</th>
                  <th className="num">{t("fin.revenue")}</th>
                  <th className="num">{t("fin.expenses")}</th>
                  <th className="num">{t("fin.profit")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="muted">{t("profit.noBatchRecords")}</td>
                  </tr>
                ) : (
                  rows.map((b) => (
                    <tr key={b.batch_id}>
                      <td data-label={t("batch.code")}>
                        <Link to={`/batches/${b.batch_id}`}>{b.code}</Link> <StatusBadge s={b.status} />
                        {b.shed && <small className="muted"> · {b.shed}</small>}
                      </td>
                      <td className="num" data-label={t("fin.revenue")}>{fmt.money0(b.revenue)}</td>
                      <td className="num" data-label={t("fin.expenses")}>{fmt.money0(b.expenses)}</td>
                      <td className={`num ${Number(b.profit) < 0 ? "tone-bad" : "tone-good"}`} data-label={t("fin.profit")}>
                        <strong>{fmt.money0(b.profit)}</strong>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------ 4. stock days left */

interface StockData {
  window_days: number;
  low_days: number;
  items: { item_id: number; name: string; category: string; unit: string; on_hand: string; avg_daily_use: string | null; days_left: string | null; low: boolean; out_of_stock: boolean }[];
}

export function StockCard({ farmId }: { farmId: number }) {
  const t = useT();
  const label = useEnumLabel();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["dash-stock", farmId], queryFn: () => get<StockData>(`/farms/${farmId}/dashboard/stock`) });
  return (
    <Card title={t("stock.title")} subtitle={t("stock.sub")} tag={<DataTag kind="estimated" />} actions={<LinkButton to="/inventory" variant="ghost">{t("common.viewAll")}</LinkButton>}>
      {isLoading ? (
        <Loading />
      ) : error ? (
        <ErrorBox error={error} onRetry={refetch} />
      ) : !data?.items.length ? (
        <EmptyState icon="📦" title={t("stock.empty")} body={t("stock.emptyBody")} action={<LinkButton to="/inventory">{t("stock.add")}</LinkButton>} />
      ) : (
        <>
          <ul className="stock-list">
            {data.items.map((i) => (
              <li key={i.item_id} className={i.low || i.out_of_stock ? "stock-low" : ""}>
                <div>
                  <strong>{i.name}</strong> <small className="muted">· {label(i.category)}</small>
                  <small className="muted block">
                    {t("stock.onHand", { qty: fmt.num(i.on_hand, 1), unit: i.unit })} ·{" "}
                    {i.avg_daily_use ? t("stock.perDay", { qty: fmt.num(i.avg_daily_use, 1), unit: i.unit }) : t("stock.noUse")}
                  </small>
                </div>
                <div className="stock-days">
                  {i.out_of_stock ? (
                    <Badge tone="bad"><Icon e="⚠" size={14} /> {t("stock.out")}</Badge>
                  ) : i.days_left === null ? (
                    <span className="muted small">—</span>
                  ) : (
                    <Badge tone={i.low ? "bad" : Number(i.days_left) < 10 ? "warn" : "good"}>
                      {i.low ? <Icon e="⚠" size={14} /> : null}
                      {t("stock.daysLeft", { n: fmt.num(i.days_left, Number(i.days_left) < 10 ? 1 : 0) })}
                    </Badge>
                  )}
                </div>
              </li>
            ))}
          </ul>
          <p className="muted small">{t("stock.note", { days: data.window_days, low: data.low_days })}</p>
        </>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------ 5. attendance today */

const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });

interface AttendanceData {
  summary: Record<string, number>;
  workers: { worker_id: number; name: string; role_title: string | null; status: string; tasks_done: number; tasks_pending: number; check_in_at?: string | null; check_out_at?: string | null }[];
}

const ATT_TONE: Record<string, string> = { present: "good", half_day: "warn", absent: "bad", leave: "neutral", not_marked: "neutral" };

export function AttendanceCard({ farmId }: { farmId: number }) {
  const t = useT();
  const label = useEnumLabel();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["dash-attendance", farmId], queryFn: () => get<AttendanceData>(`/farms/${farmId}/dashboard/attendance`) });
  return (
    <Card
      title={t("attendance.titleTasks")}
      subtitle={t("attendance.sub")}
      tag={<DataTag kind="actual" />}
      actions={
        <>
          <LinkButton to="/tasks?new=1" variant="ghost" size="sm"><Plus size={16} strokeWidth={2} aria-hidden /> {t("task.addShort")}</LinkButton>
          <LinkButton to="/workers" variant="ghost" size="sm">{t("attendance.mark")}</LinkButton>
        </>
      }
    >
      {isLoading ? (
        <Loading />
      ) : error ? (
        <ErrorBox error={error} onRetry={refetch} />
      ) : !data?.workers.length ? (
        <EmptyState icon="👷" title={t("attendance.empty")} body={t("attendance.emptyBody")} action={<LinkButton to="/workers">{t("attendance.addWorker")}</LinkButton>} />
      ) : (
        <>
          <p className="att-summary">
            <Badge tone="good">{t("attendance.present", { n: (data.summary.present || 0) + (data.summary.half_day || 0) })}</Badge>{" "}
            <Badge tone="bad">{t("attendance.absent", { n: (data.summary.absent || 0) + (data.summary.leave || 0) })}</Badge>{" "}
            {data.summary.not_marked ? <Badge>{t("attendance.notMarked", { n: data.summary.not_marked })}</Badge> : null}
          </p>
          {data.workers.every((w) => w.tasks_done + w.tasks_pending === 0) && (
            <div className="att-notasks">
              <p>{t("attendance.noTasksToday")}</p>
              <LinkButton to="/tasks?new=1" size="sm"><Plus size={16} strokeWidth={2} aria-hidden /> {t("task.addShort")}</LinkButton>
            </div>
          )}
          <ul className="att-list">
            {data.workers.map((w) => (
              <li key={w.worker_id}>
                <div>
                  <strong>{w.name}</strong>
                  {w.role_title && <small className="muted"> · {w.role_title}</small>}
                  <small className="muted block">
                    {w.tasks_done + w.tasks_pending === 0 ? t("attendance.noTasks") : t("attendance.tasks", { done: w.tasks_done, pending: w.tasks_pending })}
                  </small>
                  {w.check_in_at && (
                    <small className="muted block">
                      {w.check_out_at ? t("attendance.inOut", { in: clock(w.check_in_at), out: clock(w.check_out_at) }) : t("attendance.inAt", { in: clock(w.check_in_at) })}
                    </small>
                  )}
                </div>
                <Badge tone={ATT_TONE[w.status] || "neutral"}>{label(w.status)}</Badge>
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------ 6. 30-day trends per batch */

interface TrendsData {
  dates: string[];
  batches: { batch_id: number; code: string; shed: string | null; mortality: (number | null)[]; feed_kg: (string | null)[]; avg_weight_kg: (string | null)[]; has_data: boolean }[];
}

export function TrendsCard({ farmId }: { farmId: number }) {
  const t = useT();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["dash-trends", farmId], queryFn: () => get<TrendsData>(`/farms/${farmId}/dashboard/trends?days=30`) });
  const batches = (data?.batches || []).slice(0, MAX_SERIES);
  const series = (pick: (b: TrendsData["batches"][number]) => (number | string | null)[], connectGaps = false) =>
    batches.map((b, i) => ({
      name: `${b.code}${b.shed ? ` · ${b.shed}` : ""}`,
      color: SERIES[i],
      connectGaps,
      points: pick(b).map((v, k): Point => ({ label: shortDate(data!.dates[k]), value: v === null ? null : Number(v) })),
    }));
  const charts: { key: string; unit: string; s: ReturnType<typeof series> }[] = data
    ? [
        { key: "mortality", unit: t("trends.unitBirds"), s: series((b) => b.mortality) },
        { key: "feed", unit: "kg", s: series((b) => b.feed_kg) },
        { key: "weight", unit: "kg", s: series((b) => b.avg_weight_kg, true) },
      ]
    : [];
  return (
    <Card title={t("trends.title")} subtitle={t("trends.sub")} tag={<DataTag kind="actual" />} actions={<LinkButton to="/analytics" variant="ghost">{t("common.viewAll")}</LinkButton>}>
      {isLoading ? (
        <Loading />
      ) : error ? (
        <ErrorBox error={error} onRetry={refetch} />
      ) : !data?.batches.length ? (
        <EmptyState icon="📈" title={t("empty.batches")} action={<LinkButton to="/farm">{t("setup.go.batch")}</LinkButton>} />
      ) : !data.batches.some((b) => b.has_data) ? (
        <EmptyState icon="📈" title={t("trends.empty")} body={t("trends.emptyBody")} action={<LinkButton to="/record">{t("nav.record")}</LinkButton>} />
      ) : (
        <div className="trend-grid">
          {charts.map((c) => {
            const has = c.s.some((s) => s.points.some((p) => p.value !== null));
            return (
              <figure key={c.key} className="trend-item">
                <h3 className="sub-title">{t(`trends.${c.key}`)} <small className="muted">({c.unit})</small></h3>
                {has ? <LineChart ariaLabel={t(`trends.${c.key}`)} series={c.s} height={120} valueLabels /> : <p className="muted small">{t("trends.noneYet")}</p>}
              </figure>
            );
          })}
          {data.batches.length > MAX_SERIES && <p className="muted small">{t("trends.capped", { n: MAX_SERIES })}</p>}
          <p className="muted small">{t("trends.gaps")}</p>
        </div>
      )}
    </Card>
  );
}

/** Extra owner cards, laid out under the existing dashboard sections. */
export function OwnerExtraCards({ children }: { children?: ReactNode }) {
  const { farm } = useFarm();
  if (!farm) return null;
  const caps = farmCaps(farm);
  return (
    <>
      <div className="dash-grid cols-2">
        {caps.manage ? <AttendanceCard farmId={farm.id} /> : <RecentOrdersCard />}
        <StockCard farmId={farm.id} />
      </div>
      <TrendsCard farmId={farm.id} />
      <div className="dash-grid cols-2">
        {caps.finance && <ProfitCard farmId={farm.id} />}
        {caps.manage && <RecentOrdersCard />}
        {children}
      </div>
    </>
  );
}
