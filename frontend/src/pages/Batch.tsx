import { Fragment, useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart, LineChart } from "../components/charts";
import { Button, Card, DataTag, EmptyState, ErrorBox, Field, LinkButton, Loading, Modal, Notice, PageHeader, Stat, StatusBadge, Tabs, TextArea, clean } from "../components/ui";
import { Icon } from "../components/Icon";
import { useEnumLabel, useT } from "../i18n";
import { get, patch, post, put } from "../lib/api";
import { farmCaps, useFarm } from "../lib/farm";
import { fmt, today } from "../lib/format";
import type { Batch } from "../lib/types";
import { Documents } from "./Shared";

interface Series {
  days: { date: string; mortality: number | null; feed_kg: string | null; water_litres: string | null; avg_weight_kg: string | null }[];
}

interface Financials {
  actual: Record<string, string | number | null | Record<string, string>> & { costs_by_category: Record<string, string>; revenue_by_category: Record<string, string> };
  estimated: { available: boolean; reason?: string; expected_birds?: number; expected_kg?: string; expected_revenue?: string; costs_to_date?: string; expected_profit_before_remaining_costs?: string };
}

interface Insight {
  id: number;
  title: string;
  body: string;
  category: string;
  method: string;
  confidence: string | null;
  generated_at: string;
}

export function BatchPage() {
  const t = useT();
  const label = useEnumLabel();
  const { id } = useParams();
  const { farm } = useFarm();
  const caps = farmCaps(farm);
  const qc = useQueryClient();
  const [tab, setTab] = useState<"overview" | "finance" | "settlement" | "documents">("overview");
  const [editPlan, setEditPlan] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const batchQ = useQuery({ queryKey: ["batch", farm?.id, id], queryFn: () => get<Batch>(`/farms/${farm!.id}/batches/${id}`), enabled: !!farm });
  const seriesQ = useQuery({ queryKey: ["series", farm?.id, id], queryFn: () => get<Series>(`/farms/${farm!.id}/batches/${id}/series`), enabled: !!farm });
  const insightsQ = useQuery({ queryKey: ["insights", farm?.id, id], queryFn: () => get<Insight[]>(`/ai/insights?farm_id=${farm!.id}&batch_id=${id}`), enabled: !!farm });
  if (!farm) return <Loading />;
  if (batchQ.isLoading) return <Loading />;
  if (batchQ.error || !batchQ.data) return <ErrorBox error={batchQ.error || t("common.notFound")} />;
  const b = batchQ.data;
  const s = b.stats;
  const days = seriesQ.data?.days || [];

  const changeStatus = async (status: string) => {
    if (!window.confirm(t("batch.confirmStatus", { s: label(status) }))) return;
    setErr(null);
    try {
      await post(`/farms/${farm.id}/batches/${b.id}/status`, { status, actual_end_date: status === "completed" ? today() : undefined });
      qc.invalidateQueries();
    } catch (e) {
      setErr(e);
    }
  };
  const genInsights = async () => {
    setErr(null);
    try {
      await post(`/ai/insights/generate?farm_id=${farm.id}&batch_id=${b.id}`);
      insightsQ.refetch();
    } catch (e) {
      setErr(e);
    }
  };
  const tabs: { id: "overview" | "finance" | "settlement" | "documents"; label: string }[] = [{ id: "overview", label: t("batch.tab.overview") }];
  if (caps.finance) tabs.push({ id: "finance", label: t("batch.tab.finance") });
  if (caps.finance && b.batch_type === "company") tabs.push({ id: "settlement", label: t("batch.tab.settlement") });
  tabs.push({ id: "documents", label: t("farm.tab.documents") });

  return (
    <>
      <PageHeader
        title={`${t("batch.batch")} ${b.code}`}
        subtitle={
          <>
            {b.shed_name} · {b.contract_type ? t(`contractType.${b.contract_type}`) : label(b.batch_type)}{b.company_name ? ` · ${b.company_name}` : ""}{b.breed ? ` · ${b.breed}` : ""} · {t("batch.placed")} {fmt.date(b.placement_date)} · <StatusBadge s={b.status} />
          </>
        }
        actions={
          caps.manage && (
            <>
              {b.status === "planned" && <Button onClick={() => changeStatus("active")}>{t("batch.activate")}</Button>}
              {b.status === "active" && <Button variant="secondary" onClick={() => changeStatus("completed")}>{t("batch.complete")}</Button>}
              {b.status === "completed" && <Button variant="secondary" onClick={() => changeStatus("closed")}>{t("batch.close")}</Button>}
              {(b.status === "active" || b.status === "planned") && <Button variant="ghost" onClick={() => changeStatus("cancelled")}>{t("batch.cancel")}</Button>}
              <Button variant="ghost" onClick={() => setEditPlan(true)}>{t("batch.editPlan")}</Button>
            </>
          )
        }
      />
      <ErrorBox error={err} />
      <Tabs value={tab} onChange={setTab} tabs={tabs} />
      {tab === "overview" && (
        <>
          <h2 className="section-title">
            {t("dash.today")} <DataTag kind="actual" />
          </h2>
          <div className="stats">
            <Stat label={t("batch.age")} value={t("common.days", { n: s.age_days })} />
            <Stat label={t("stat.liveBirds")} value={fmt.int(s.live_birds)} hint={`${t("batch.chicks")}: ${fmt.int(s.chicks_placed)}`} />
            <Stat label={t("stat.mortalityTotal")} value={fmt.int(s.mortality_total)} hint={fmt.pct(s.mortality_pct)} tone={Number(s.mortality_pct) > 5 ? "bad" : undefined} />
            <Stat label={t("stat.mortalityToday")} value={fmt.int(s.mortality_today)} hint={t("stat.last7", { n: s.mortality_7d })} />
            <Stat label={t("stat.feedStock")} value={fmt.kg(s.feed_stock_kg)} hint={`${t("stat.consumed")}: ${fmt.kg(s.feed_consumed_kg)}`} tone={Number(s.feed_stock_kg) < 0 ? "bad" : undefined} />
            <Stat
              label={t("stat.feedToday")}
              value={fmt.kg(s.feed_consumed_today_kg)}
              hint={
                s.expected_feed_today_kg ? (
                  <>
                    {t("stat.expected")}: {fmt.kg(s.expected_feed_today_kg)} <DataTag kind="estimated" />
                  </>
                ) : undefined
              }
            />
            <Stat label={t("stat.avgWeight")} value={fmt.kg(s.latest_avg_weight_kg)} hint={s.latest_weight_date ? fmt.date(s.latest_weight_date) : t("empty.weightShort")} />
            <Stat label="FCR" value={s.fcr ? fmt.num(s.fcr, 2) : "—"} hint={s.fcr_basis ? <DataTag kind={s.fcr_basis} /> : t("batch.fcrNeeds")} />
            <Stat label={t("stat.sold")} value={fmt.int(s.birds_sold)} hint={s.birds_culled ? `${t("stat.culled")}: ${s.birds_culled}` : undefined} />
          </div>
          {caps.ops && b.status === "active" && (
            <div className="btn-row">
              <LinkButton to="/record" size="lg">
                <Icon e="➕" /> {t("nav.record")}
              </LinkButton>
            </div>
          )}
          <div className="grid-2">
            <Card title={t("batch.mortalityChart")} tag={<DataTag kind="actual" />}>
              {days.some((d) => d.mortality !== null) ? (
                <BarChart ariaLabel={t("batch.mortalityChart")} color="var(--c-bad)" points={days.map((d) => ({ label: fmt.date(d.date), value: d.mortality }))} />
              ) : (
                <p className="muted">{t("empty.records")}</p>
              )}
            </Card>
            <Card title={t("batch.feedChart")} tag={<DataTag kind="actual" />}>
              {days.some((d) => d.feed_kg !== null) ? (
                <BarChart ariaLabel={t("batch.feedChart")} unit=" kg" points={days.map((d) => ({ label: fmt.date(d.date), value: d.feed_kg === null ? null : Number(d.feed_kg) }))} />
              ) : (
                <p className="muted">{t("empty.records")}</p>
              )}
            </Card>
            <Card title={t("batch.growthChart")} tag={<DataTag kind="actual" />}>
              {days.some((d) => d.avg_weight_kg !== null) ? (
                <LineChart ariaLabel={t("batch.growthChart")} series={[{ name: t("stat.avgWeight"), color: "var(--c-primary)", points: days.map((d) => ({ label: fmt.date(d.date), value: d.avg_weight_kg === null ? null : Number(d.avg_weight_kg) })) }]} />
              ) : (
                <p className="muted">{t("empty.weight")}</p>
              )}
            </Card>
            <Card title={t("batch.waterChart")} tag={<DataTag kind="actual" />}>
              {days.some((d) => d.water_litres !== null) ? (
                <BarChart ariaLabel={t("batch.waterChart")} color="var(--c-info)" unit=" L" points={days.map((d) => ({ label: fmt.date(d.date), value: d.water_litres === null ? null : Number(d.water_litres) }))} />
              ) : (
                <p className="muted">{t("empty.records")}</p>
              )}
            </Card>
          </div>
          <Card
            title={t("ai.insights")}
            tag={<DataTag kind="ai_interpretation" />}
            actions={
              !caps.worker && (
                <Button variant="secondary" size="sm" onClick={genInsights}>
                  ↻ {t("ai.analyse")}
                </Button>
              )
            }
          >
            {!insightsQ.data?.length ? (
              <p className="muted">{t("empty.insights")}</p>
            ) : (
              <ul className="plain-list">
                {insightsQ.data.map((i) => (
                  <li key={i.id}>
                    <strong>{i.title}</strong> <DataTag kind={i.category} />
                    <p>{i.body}</p>
                    <small className="muted">
                      {t("ai.method")}: {i.method}
                      {i.confidence ? ` · ${t("ai.confidence")}: ${i.confidence}` : ""} · {fmt.dateTime(i.generated_at)}
                    </small>
                  </li>
                ))}
              </ul>
            )}
            <p className="muted small">{t("ai.disclaimer")}</p>
          </Card>
        </>
      )}
      {tab === "finance" && <BatchFinance farmId={farm.id} batch={b} />}
      {tab === "settlement" && <Settlement farmId={farm.id} batch={b} />}
      {tab === "documents" && (
        <Card title={t("farm.tab.documents")}>
          <Documents entityType="batch" entityId={b.id} canUpload={caps.ops || caps.health} />
        </Card>
      )}
      <Modal open={editPlan} onClose={() => setEditPlan(false)} title={t("batch.editPlan")} wide>
        <PlanForm farmId={farm.id} batch={b} onDone={() => { setEditPlan(false); qc.invalidateQueries({ queryKey: ["batch"] }); }} />
      </Modal>
    </>
  );
}

function PlanForm({ farmId, batch, onDone }: { farmId: number; batch: Batch; onDone: () => void }) {
  const t = useT();
  const [f, setF] = useState({
    breed: batch.breed || "", expected_end_date: batch.expected_end_date || "", expected_mortality_pct: batch.expected_mortality_pct || "",
    expected_final_weight_kg: batch.expected_final_weight_kg || "", expected_sale_price_per_kg: batch.expected_sale_price_per_kg || "",
    expected_feed_per_bird_g_day: batch.expected_feed_per_bird_g_day || "", notes: batch.notes || "",
  });
  const [err, setErr] = useState<unknown>(null);
  const b = (k: keyof typeof f) => ({ value: f[k], onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await patch(`/farms/${farmId}/batches/${batch.id}`, { ...clean(f), version: batch.version });
      onDone();
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <form onSubmit={submit} className="form">
      <Notice>{t("batch.planHint")}</Notice>
      <div className="form-grid">
        <Field label={t("batch.breed")} {...b("breed")} />
        <Field label={t("batch.expectedEnd")} type="date" {...b("expected_end_date")} />
        <Field label={t("batch.expMortality")} type="number" step="0.01" {...b("expected_mortality_pct")} />
        <Field label={t("batch.expWeight")} type="number" step="0.001" {...b("expected_final_weight_kg")} />
        <Field label={t("batch.expPrice")} type="number" step="0.01" {...b("expected_sale_price_per_kg")} />
        <Field label={t("batch.expFeed")} type="number" step="0.1" {...b("expected_feed_per_bird_g_day")} />
      </div>
      <TextArea label={t("common.notes")} {...b("notes")} />
      <ErrorBox error={err} />
      <Button type="submit" size="lg">
        {t("common.save")}
      </Button>
    </form>
  );
}

function BatchFinance({ farmId, batch }: { farmId: number; batch: Batch }) {
  const t = useT();
  const label = useEnumLabel();
  const { data, isLoading, error } = useQuery({ queryKey: ["financials", farmId, batch.id], queryFn: () => get<Financials>(`/farms/${farmId}/batches/${batch.id}/financials`) });
  const [sc, setSc] = useState({ final_weight_kg: batch.expected_final_weight_kg || "", sale_price_per_kg: batch.expected_sale_price_per_kg || "", additional_mortality_pct: "0", remaining_costs: "0" });
  const [scenario, setScenario] = useState<Record<string, string | number | null> | null>(null);
  const [err, setErr] = useState<unknown>(null);
  if (isLoading) return <Loading />;
  if (error || !data) return <ErrorBox error={error} />;
  const a = data.actual;
  const runScenario = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      setScenario(await post(`/farms/${farmId}/batches/${batch.id}/scenario`, sc));
    } catch (e) {
      setErr(e);
    }
  };
  const row = (k: string, v: unknown, money = true) => (
    <>
      <dt>{t(`fin.${k}`)}</dt>
      <dd>{money ? fmt.money(v as string) : fmt.num(v as string)}</dd>
    </>
  );
  return (
    <>
      <div className="grid-2">
        <Card title={t("fin.actualTitle")} tag={<DataTag kind="actual" />}>
          <div className="stats stats-3">
            <Stat label={t("fin.revenue")} value={fmt.money0(a.revenue as string)} />
            <Stat label={t("fin.costs")} value={fmt.money0(a.costs as string)} />
            <Stat label={t("fin.profit")} value={fmt.money0(a.profit as string)} tone={Number(a.profit) < 0 ? "bad" : "good"} />
          </div>
          <dl className="kv">
            {row("cost_per_bird", a.cost_per_bird)}
            {row("cost_per_kg", a.cost_per_kg)}
            {row("revenue_per_bird", a.revenue_per_bird)}
            {row("profit_per_bird", a.profit_per_bird)}
            {row("profit_per_kg", a.profit_per_kg)}
            {row("cost_per_bird_placed", a.cost_per_bird_placed)}
            <dt>{t("fin.margin")}</dt>
            <dd>{fmt.pct(a.margin_pct as string)}</dd>
            <dt>{t("fin.birdsSold")}</dt>
            <dd>
              {fmt.int(a.birds_sold as number)} · {fmt.kg(a.kg_sold as string)}
            </dd>
          </dl>
          <h3>{t("fin.costsByCategory")}</h3>
          {Object.keys(a.costs_by_category).length ? (
            <dl className="kv">
              {Object.entries(a.costs_by_category).map(([k, v]) => (
                <Fragment key={k}>
                  <dt>{label(k)}</dt>
                  <dd>{fmt.money(v)}</dd>
                </Fragment>
              ))}
            </dl>
          ) : (
            <p className="muted">{t("empty.expenses")}</p>
          )}
          <LinkButton to="/finance" variant="ghost">
            {t("fin.addRecords")}
          </LinkButton>
        </Card>
        <Card title={t("fin.estimatedTitle")} tag={<DataTag kind="estimated" />}>
          {!data.estimated.available ? (
            <p className="muted">{data.estimated.reason}</p>
          ) : (
            <dl className="kv">
              <dt>{t("fin.expectedBirds")}</dt>
              <dd>{fmt.int(data.estimated.expected_birds)}</dd>
              <dt>{t("fin.expectedKg")}</dt>
              <dd>{fmt.kg(data.estimated.expected_kg)}</dd>
              <dt>{t("fin.expectedRevenue")}</dt>
              <dd>{fmt.money(data.estimated.expected_revenue)}</dd>
              <dt>{t("fin.costsToDate")}</dt>
              <dd>
                {fmt.money(data.estimated.costs_to_date)} <DataTag kind="actual" />
              </dd>
              <dt>{t("fin.expectedProfitBefore")}</dt>
              <dd>{fmt.money(data.estimated.expected_profit_before_remaining_costs)}</dd>
            </dl>
          )}
          <p className="muted small">{t("fin.estimatedNote")}</p>
        </Card>
      </div>
      <Card title={t("fin.scenarioTitle")} tag={<DataTag kind="scenario" />}>
        <form onSubmit={runScenario} className="form">
          <div className="form-grid">
            <Field label={t("fin.scWeight")} type="number" step="0.001" min="0" required value={sc.final_weight_kg} onChange={(e) => setSc({ ...sc, final_weight_kg: e.target.value })} />
            <Field label={t("fin.scPrice")} type="number" step="0.01" min="0" required value={sc.sale_price_per_kg} onChange={(e) => setSc({ ...sc, sale_price_per_kg: e.target.value })} />
            <Field label={t("fin.scMortality")} type="number" step="0.01" min="0" max="100" value={sc.additional_mortality_pct} onChange={(e) => setSc({ ...sc, additional_mortality_pct: e.target.value })} />
            <Field label={t("fin.scRemaining")} type="number" step="0.01" min="0" value={sc.remaining_costs} onChange={(e) => setSc({ ...sc, remaining_costs: e.target.value })} />
          </div>
          <ErrorBox error={err} />
          <Button type="submit">{t("fin.runScenario")}</Button>
        </form>
        {scenario && (
          <div className="scenario-result">
            <Notice tone="warn">{t("fin.scenarioNote")}</Notice>
            <div className="stats stats-3">
              <Stat label={t("fin.revenue")} value={fmt.money0(scenario.revenue as string)} />
              <Stat label={t("fin.costs")} value={fmt.money0(scenario.costs as string)} />
              <Stat label={t("fin.profit")} value={fmt.money0(scenario.profit as string)} tone={Number(scenario.profit) < 0 ? "bad" : "good"} />
            </div>
            <dl className="kv">
              {row("profit_per_bird", scenario.profit_per_bird)}
              {row("profit_per_kg", scenario.profit_per_kg)}
              {row("cost_per_kg", scenario.cost_per_kg)}
            </dl>
          </div>
        )}
      </Card>
    </>
  );
}

interface SettlementOut {
  id: number;
  status: string;
  birds_delivered: number;
  weight_delivered_kg: string;
  growing_payment: string;
  incentives: string;
  deductions: string;
  net_settlement: string;
  calculation: Record<string, string | number | null>;
  payment_reference: string | null;
  paid_at: string | null;
  version: number;
}

function Settlement({ farmId, batch }: { farmId: number; batch: Batch }) {
  const t = useT();
  const qc = useQueryClient();
  const base = `/farms/${farmId}/batches/${batch.id}/settlement`;
  const { data: saved, isLoading } = useQuery({ queryKey: ["settlement", batch.id], queryFn: () => get<SettlementOut | null>(base) });
  const [f, setF] = useState({ birds_delivered: "", weight_delivered_kg: "", extra_incentives: "0", extra_deductions: "0", feed_consumed_kg: "", notes: "" });
  const [preview, setPreview] = useState<Record<string, string | number | null> | null>(null);
  const [ref, setRef] = useState("");
  const [err, setErr] = useState<unknown>(null);
  if (!batch.contract_id) return <EmptyState icon="📄" title={t("settle.noContract")} body={t("settle.noContractBody")} />;
  if (isLoading) return <Loading />;
  const body = () => clean({ ...f, birds_delivered: Number(f.birds_delivered) });
  const run = async (fn: () => Promise<unknown>) => {
    setErr(null);
    try {
      await fn();
      qc.invalidateQueries({ queryKey: ["settlement", batch.id] });
      qc.invalidateQueries({ queryKey: ["financials"] });
    } catch (e) {
      setErr(e);
    }
  };
  const calc = (r: Record<string, unknown>) => (
    <dl className="kv">
      <dt>{t("settle.growing")}</dt>
      <dd>{fmt.money(r.growing_payment as string)}</dd>
      <dt>+ {t("settle.incentives")}</dt>
      <dd>{fmt.money(r.incentives as string)}</dd>
      <dt>− {t("settle.deductions")}</dt>
      <dd>{fmt.money(r.deductions as string)}</dd>
      <dt>
        <strong>= {t("settle.net")}</strong>
      </dt>
      <dd>
        <strong>{fmt.money(r.net_settlement as string)}</strong>
      </dd>
      {r.fcr ? (
        <>
          <dt>FCR</dt>
          <dd>{fmt.num(r.fcr as string, 2)}</dd>
        </>
      ) : null}
    </dl>
  );
  return (
    <div className="grid-2">
      <Card title={t("settle.title")} tag={<DataTag kind="actual" />}>
        <Notice>{t("settle.formula")}</Notice>
        {saved && saved.status !== "draft" ? (
          <p className="muted">{t("settle.locked")}</p>
        ) : (
          <form
            className="form"
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => setPreview(await post(`${base}/preview`, body())));
            }}
          >
            <div className="form-grid">
              <Field label={t("settle.birdsDelivered")} type="number" min="0" required value={f.birds_delivered} onChange={(e) => setF({ ...f, birds_delivered: e.target.value })} />
              <Field label={t("settle.weightDelivered")} type="number" step="0.001" min="0" required value={f.weight_delivered_kg} onChange={(e) => setF({ ...f, weight_delivered_kg: e.target.value })} />
              <Field label={t("settle.extraIncentives")} type="number" step="0.01" min="0" value={f.extra_incentives} onChange={(e) => setF({ ...f, extra_incentives: e.target.value })} />
              <Field label={t("settle.extraDeductions")} type="number" step="0.01" min="0" value={f.extra_deductions} onChange={(e) => setF({ ...f, extra_deductions: e.target.value })} />
              <Field label={t("settle.feedOverride")} type="number" step="0.001" min="0" value={f.feed_consumed_kg} onChange={(e) => setF({ ...f, feed_consumed_kg: e.target.value })} hint={t("settle.feedHint")} />
            </div>
            <div className="btn-row">
              <Button type="submit" variant="secondary">
                {t("settle.preview")}
              </Button>
              {preview && (
                <Button type="button" onClick={() => run(() => put(base, body()))}>
                  {t("settle.save")}
                </Button>
              )}
            </div>
          </form>
        )}
        {preview && !saved && calc(preview)}
        <ErrorBox error={err} />
      </Card>
      <Card title={t("settle.saved")}>
        {!saved ? (
          <p className="muted">{t("empty.settlement")}</p>
        ) : (
          <>
            <p>
              <StatusBadge s={saved.status} /> {saved.payment_reference && <span className="muted">· {saved.payment_reference}</span>}
            </p>
            {calc(saved as unknown as Record<string, unknown>)}
            {saved.status === "draft" && <Button onClick={() => run(() => post(`${base}/status`, { status: "confirmed" }))}>{t("settle.confirm")}</Button>}
            {saved.status === "confirmed" && (
              <form
                className="inline-form"
                onSubmit={(e) => {
                  e.preventDefault();
                  run(() => post(`${base}/status`, { status: "paid", payment_reference: ref }));
                }}
              >
                <Field label={t("settle.paymentRef")} required value={ref} onChange={(e) => setRef(e.target.value)} hint={t("settle.paymentRefHint")} />
                <Button type="submit">{t("settle.markPaid")}</Button>
              </form>
            )}
          </>
        )}
      </Card>
    </div>
  );
}

