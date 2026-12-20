import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart, LineChart } from "../components/charts";
import { Button, Card, Check, DataTag, EmptyState, ErrorBox, Field, LinkButton, Loading, Modal, Notice, PageHeader, Select, Stat, StatusBadge, Table, Tabs, TextArea, clean } from "../components/ui";
import { Icon } from "../components/Icon";
import { useEnumLabel, useT } from "../i18n";
import { del, get, post } from "../lib/api";
import { farmCaps, useBatches, useFarm, useMeta } from "../lib/farm";
import { fmt, today } from "../lib/format";
import type { Farm } from "../lib/types";

interface Expense {
  id: number;
  batch_id: number | null;
  category: string;
  amount: string;
  expense_date: string;
  description: string | null;
  invoice_number: string | null;
  payment_reference: string | null;
}
interface Revenue {
  id: number;
  batch_id: number | null;
  category: string;
  birds_sold: number | null;
  weight_kg: string | null;
  unit_price: string | null;
  amount: string;
  revenue_date: string;
  buyer_name: string | null;
  payment_reference: string | null;
}

export function FinancePage() {
  const t = useT();
  const label = useEnumLabel();
  const { farm } = useFarm();
  const caps = farmCaps(farm);
  const [tab, setTab] = useState<"summary" | "expenses" | "revenue">("summary");
  const [modal, setModal] = useState<null | "expense" | "revenue">(null);
  const qc = useQueryClient();
  const year = new Date().getFullYear();
  const summary = useQuery({
    queryKey: ["finance-summary", farm?.id],
    queryFn: () => get<{ revenue: string; expenses: string; profit: string; by_category: Record<string, string> }>(`/finance/summary?farm_id=${farm!.id}`),
    enabled: !!farm && caps.finance,
  });
  const prof = useQuery({
    queryKey: ["profitability", farm?.id, year],
    queryFn: () => get<{ rows: { period: string; revenue: string; expenses: string; profit: string }[] }>(`/finance/profitability?farm_id=${farm!.id}&granularity=month&year=${year}`),
    enabled: !!farm && caps.finance,
  });
  const expenses = useQuery({ queryKey: ["expenses", farm?.id], queryFn: () => get<Expense[]>(`/farms/${farm!.id}/expenses`), enabled: !!farm && caps.finance && tab === "expenses" });
  const revenues = useQuery({ queryKey: ["revenues", farm?.id], queryFn: () => get<Revenue[]>(`/farms/${farm!.id}/revenues`), enabled: !!farm && caps.finance && tab === "revenue" });
  const { data: batches = [] } = useBatches(farm?.id ?? null);
  const [err, setErr] = useState<unknown>(null);
  if (!farm) return <EmptyState icon="🏡" title={t("empty.farms")} />;
  if (!caps.finance) return <Notice tone="warn">{t("perm.noFinance")}</Notice>;
  const batchCode = (id: number | null) => batches.find((b) => b.id === id)?.code || "—";
  const refresh = () => qc.invalidateQueries({ predicate: (q) => ["finance-summary", "profitability", "expenses", "revenues", "financials", "dashboard"].includes(String(q.queryKey[0])) });
  const s = summary.data;
  const rows = prof.data?.rows || [];
  return (
    <>
      <PageHeader
        title={t("nav.finance")}
        subtitle={farm.name}
        actions={
          <>
            <Button onClick={() => setModal("expense")}><Icon e="➖" /> {t("fin.addExpense")}</Button>
            <Button variant="secondary" onClick={() => setModal("revenue")}><Icon e="➕" /> {t("fin.addRevenue")}</Button>
          </>
        }
      />
      <Notice>{t("fin.deterministic")}</Notice>
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "summary", label: t("fin.summary") }, { id: "expenses", label: t("fin.expenses") }, { id: "revenue", label: t("fin.revenue") }]} />
      <ErrorBox error={err || summary.error} />
      {tab === "summary" &&
        (summary.isLoading ? (
          <Loading />
        ) : (
          <>
            <h2 className="section-title">
              {t("fin.allTime")} <DataTag kind="actual" />
            </h2>
            <div className="stats stats-3">
              <Stat label={t("fin.revenue")} value={fmt.money0(s?.revenue)} />
              <Stat label={t("fin.expenses")} value={fmt.money0(s?.expenses)} />
              <Stat label={t("fin.profit")} value={fmt.money0(s?.profit)} tone={Number(s?.profit) < 0 ? "bad" : "good"} />
            </div>
            <div className="grid-2">
              <Card title={t("fin.monthly", { y: year })} tag={<DataTag kind="actual" />}>
                {rows.length ? (
                  <>
                    <LineChart
                      ariaLabel={t("fin.monthly", { y: year })}
                      series={[
                        { name: t("fin.revenue"), color: "var(--c-good)", points: rows.map((r) => ({ label: r.period, value: Number(r.revenue) })) },
                        { name: t("fin.expenses"), color: "var(--c-bad)", points: rows.map((r) => ({ label: r.period, value: Number(r.expenses) })) },
                      ]}
                    />
                    <Table
                      rows={rows}
                      rowKey={(r) => r.period}
                      columns={[
                        { key: "period", label: t("fin.period") },
                        { key: "revenue", label: t("fin.revenue"), align: "right", render: (r) => fmt.money0(r.revenue) },
                        { key: "expenses", label: t("fin.expenses"), align: "right", render: (r) => fmt.money0(r.expenses) },
                        { key: "profit", label: t("fin.profit"), align: "right", render: (r) => <span className={Number(r.profit) < 0 ? "tone-bad" : ""}>{fmt.money0(r.profit)}</span> },
                      ]}
                    />
                  </>
                ) : (
                  <EmptyState icon="₹" title={t("empty.finance")} />
                )}
              </Card>
              <Card title={t("fin.biggestExpenses")} tag={<DataTag kind="actual" />}>
                {s && Object.keys(s.by_category).length ? (
                  <BarChart ariaLabel={t("fin.biggestExpenses")} color="var(--c-accent-dark)" points={Object.entries(s.by_category).map(([k, v]) => ({ label: label(k), value: Number(v) }))} />
                ) : (
                  <p className="muted">{t("empty.expenses")}</p>
                )}
                {s && (
                  <dl className="kv">
                    {Object.entries(s.by_category).map(([k, v]) => (
                      <div key={k} className="kv-row">
                        <dt>{label(k)}</dt>
                        <dd>{fmt.money0(v)}</dd>
                      </div>
                    ))}
                  </dl>
                )}
              </Card>
            </div>
          </>
        ))}
      {tab === "expenses" &&
        (expenses.isLoading ? (
          <Loading />
        ) : (
          <Table
            rows={expenses.data || []}
            rowKey={(r) => r.id}
            empty={<EmptyState icon="🧾" title={t("empty.expenses")} action={<Button onClick={() => setModal("expense")}>{t("fin.addExpense")}</Button>} />}
            columns={[
              { key: "expense_date", label: t("common.date"), render: (r) => fmt.date(r.expense_date) },
              { key: "category", label: t("task.category"), render: (r) => label(r.category) },
              { key: "batch", label: t("batch.batch"), render: (r) => batchCode(r.batch_id) },
              { key: "description", label: t("common.description"), render: (r) => r.description || "—" },
              { key: "invoice_number", label: t("fin.invoice"), render: (r) => r.invoice_number || "—" },
              { key: "amount", label: t("fin.amount"), align: "right", render: (r) => fmt.money(r.amount) },
              {
                key: "del",
                label: "",
                render: (r) =>
                  caps.owner ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={async () => {
                        if (!window.confirm(t("fin.confirmDelete"))) return;
                        try {
                          await del(`/farms/${farm.id}/expenses/${r.id}`);
                          refresh();
                        } catch (e) {
                          setErr(e);
                        }
                      }}
                    >
                      {t("common.delete")}
                    </Button>
                  ) : null,
              },
            ]}
          />
        ))}
      {tab === "revenue" &&
        (revenues.isLoading ? (
          <Loading />
        ) : (
          <Table
            rows={revenues.data || []}
            rowKey={(r) => r.id}
            empty={<EmptyState icon="💰" title={t("empty.revenue")} action={<Button onClick={() => setModal("revenue")}>{t("fin.addRevenue")}</Button>} />}
            columns={[
              { key: "revenue_date", label: t("common.date"), render: (r) => fmt.date(r.revenue_date) },
              { key: "category", label: t("task.category"), render: (r) => label(r.category) },
              { key: "batch", label: t("batch.batch"), render: (r) => batchCode(r.batch_id) },
              { key: "sold", label: t("fin.birdsSold"), align: "right", render: (r) => (r.birds_sold ? `${fmt.int(r.birds_sold)} · ${fmt.kg(r.weight_kg)}` : "—") },
              { key: "buyer_name", label: t("fin.buyer"), render: (r) => r.buyer_name || "—" },
              { key: "payment_reference", label: t("fin.paymentRef"), render: (r) => r.payment_reference || "—" },
              { key: "amount", label: t("fin.amount"), align: "right", render: (r) => fmt.money(r.amount) },
            ]}
          />
        ))}
      <Modal open={modal !== null} onClose={() => setModal(null)} title={modal === "revenue" ? t("fin.addRevenue") : t("fin.addExpense")} wide>
        {modal === "expense" && <ExpenseForm farm={farm} onDone={() => { setModal(null); refresh(); }} />}
        {modal === "revenue" && <RevenueForm farm={farm} onDone={() => { setModal(null); refresh(); }} />}
      </Modal>
    </>
  );
}

function ExpenseForm({ farm, onDone }: { farm: Farm; onDone: () => void }) {
  const t = useT();
  const label = useEnumLabel();
  const { data: meta } = useMeta();
  const { data: batches = [] } = useBatches(farm.id);
  const [f, setF] = useState({ category: "feed", amount: "", expense_date: today(), batch_id: "", description: "", invoice_number: "", payment_method: "", payment_reference: "" });
  const [err, setErr] = useState<unknown>(null);
  const b = (k: keyof typeof f) => ({ value: f[k], onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await post(`/farms/${farm.id}/expenses`, clean({ ...f, batch_id: f.batch_id ? Number(f.batch_id) : "", client_ref: `exp-${crypto.randomUUID?.() || Date.now()}` }));
      onDone();
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <form onSubmit={submit} className="form">
      <div className="form-grid">
        <Select label={t("task.category")} {...b("category")} options={(meta?.expense_categories || ["other"]).map((c) => ({ value: c, label: label(c) }))} />
        <Field label={t("fin.amount")} type="number" step="0.01" min="0.01" required {...b("amount")} />
        <Field label={t("common.date")} type="date" max={today()} {...b("expense_date")} />
        <Select label={t("batch.batch")} {...b("batch_id")} placeholder={t("fin.farmLevel")} options={batches.map((x) => ({ value: x.id, label: `${x.code} (${x.shed_name})` }))} />
        <Field label={t("fin.invoice")} {...b("invoice_number")} />
        <Field label={t("fin.paymentMethod")} {...b("payment_method")} placeholder={t("fin.paymentMethodEg")} />
        <Field label={t("fin.paymentRef")} {...b("payment_reference")} />
      </div>
      <TextArea label={t("common.description")} {...b("description")} />
      <ErrorBox error={err} />
      <Button type="submit" size="lg">{t("common.save")}</Button>
      <p className="muted small">{t("fin.receiptHint")}</p>
    </form>
  );
}

function RevenueForm({ farm, onDone }: { farm: Farm; onDone: () => void }) {
  const t = useT();
  const label = useEnumLabel();
  const { data: meta } = useMeta();
  const { data: batches = [] } = useBatches(farm.id);
  const [f, setF] = useState({ category: "bird_sale", revenue_date: today(), batch_id: "", birds_sold: "", weight_kg: "", unit_price: "", price_basis: "per_kg", amount: "", buyer_name: "", payment_reference: "", description: "" });
  const [recordBirds, setRecordBirds] = useState(true);
  const [err, setErr] = useState<unknown>(null);
  const b = (k: keyof typeof f) => ({ value: f[k], onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  const isSale = f.category === "bird_sale";
  const computed = isSale && f.unit_price ? (f.price_basis === "per_kg" ? Number(f.weight_kg) * Number(f.unit_price) : Number(f.birds_sold) * Number(f.unit_price)) : null;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await post(
        `/farms/${farm.id}/revenues`,
        clean({
          ...f,
          batch_id: f.batch_id ? Number(f.batch_id) : "",
          birds_sold: f.birds_sold ? Number(f.birds_sold) : "",
          price_basis: isSale ? f.price_basis : "",
          amount: isSale && f.unit_price ? "" : f.amount,
          record_bird_sale: isSale && recordBirds,
          client_ref: `rev-${crypto.randomUUID?.() || Date.now()}`,
        }),
      );
      onDone();
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <form onSubmit={submit} className="form">
      <div className="form-grid">
        <Select label={t("task.category")} {...b("category")} options={(meta?.revenue_categories || ["other"]).filter((c) => c !== "company_settlement").map((c) => ({ value: c, label: label(c) }))} hint={t("fin.settlementHint")} />
        <Field label={t("common.date")} type="date" max={today()} {...b("revenue_date")} />
        <Select label={t("batch.batch")} required={isSale} {...b("batch_id")} placeholder={t("fin.farmLevel")} options={batches.map((x) => ({ value: x.id, label: `${x.code} (${x.shed_name})` }))} />
        {isSale && (
          <>
            <Field label={t("fin.birdsSold")} type="number" min="1" required {...b("birds_sold")} />
            <Field label={t("fin.weightSold")} type="number" step="0.001" min="0" {...b("weight_kg")} />
            <Select label={t("fin.priceBasis")} {...b("price_basis")} options={["per_kg", "per_bird"].map((x) => ({ value: x, label: label(x) }))} />
            <Field label={t("fin.unitPrice")} type="number" step="0.01" min="0" {...b("unit_price")} />
          </>
        )}
        {(!isSale || !f.unit_price) && <Field label={t("fin.amount")} type="number" step="0.01" min="0.01" required={!isSale || !f.unit_price} {...b("amount")} />}
        <Field label={t("fin.buyer")} {...b("buyer_name")} />
        <Field label={t("fin.paymentRef")} {...b("payment_reference")} />
      </div>
      {computed !== null && !Number.isNaN(computed) && (
        <p className="big-number">
          {t("fin.amount")}: <strong>{fmt.money(computed)}</strong> <small className="muted">({t("fin.serverComputes")})</small>
        </p>
      )}
      {isSale && <Check label={t("fin.recordBirdsLeaving")} checked={recordBirds} onChange={(e) => setRecordBirds(e.target.checked)} />}
      <TextArea label={t("common.description")} {...b("description")} />
      <ErrorBox error={err} />
      <Button type="submit" size="lg">{t("common.save")}</Button>
    </form>
  );
}

/* ------------------------------------------------------------------ analytics & batch comparison */

interface PerfRow {
  batch_id: number;
  code: string;
  shed: string;
  status: string;
  batch_type: string;
  placement_date: string;
  age_days: number;
  chicks_placed: number;
  live_birds: number;
  mortality_pct: string;
  feed_consumed_kg: string;
  avg_weight_kg: string | null;
  fcr: string | null;
  fcr_basis: string | null;
  revenue?: string;
  costs?: string;
  profit?: string;
}

export function AnalyticsPage() {
  const t = useT();
  const { farm } = useFarm();
  const [metric, setMetric] = useState("mortality");
  const [days, setDays] = useState("30");
  const [compare, setCompare] = useState<number[]>([]);
  const perf = useQuery({ queryKey: ["performance", farm?.id], queryFn: () => get<{ batches: PerfRow[]; sheds: { shed: string; batches: number; chicks_placed: number; mortality: number; mortality_pct: string }[]; finance_visible: boolean }>(`/farms/${farm!.id}/analytics/performance`), enabled: !!farm });
  const trend = useQuery({ queryKey: ["trends", farm?.id, metric, days], queryFn: () => get<{ points: { date: string; value: string | null }[] }>(`/farms/${farm!.id}/analytics/trends?metric=${metric}&days=${days}`), enabled: !!farm });
  const cmp = useQuery({
    queryKey: ["comparison", farm?.id, compare.join(",")],
    queryFn: () => get<{ batches: Record<string, unknown>[] }>(`/farms/${farm!.id}/analytics/batch-comparison?batch_ids=${compare.join(",")}`),
    enabled: !!farm && compare.length >= 2,
  });
  if (!farm) return <EmptyState icon="🏡" title={t("empty.farms")} />;
  const fin = perf.data?.finance_visible;
  const cmpRows = cmp.data?.batches || [];
  const cmpKeys = cmpRows.length ? Object.keys(cmpRows[0]).filter((k) => !["batch_id", "code", "data_category"].includes(k) && typeof cmpRows[0][k] !== "object") : [];
  return (
    <>
      <PageHeader title={t("nav.analytics")} subtitle={farm.name} />
      <Card
        title={t("analytics.trends")}
        tag={<DataTag kind="actual" />}
        actions={
          <>
            <Select label={t("analytics.metric")} value={metric} onChange={(e) => setMetric(e.target.value)} options={["mortality", "feed", "water", "weight", "maintenance", ...(fin ? ["costs", "revenue"] : [])].map((m) => ({ value: m, label: t(`analytics.m.${m}`) }))} />
            <Select label={t("analytics.period")} value={days} onChange={(e) => setDays(e.target.value)} options={["7", "30", "90", "365"].map((d) => ({ value: d, label: t("analytics.lastDays", { n: d }) }))} />
          </>
        }
      >
        <ErrorBox error={trend.error} />
        {trend.data?.points.some((p) => p.value !== null) ? (
          <LineChart ariaLabel={t(`analytics.m.${metric}`)} series={[{ name: t(`analytics.m.${metric}`), color: "var(--c-primary)", points: trend.data.points.map((p) => ({ label: fmt.date(p.date), value: p.value === null ? null : Number(p.value) })) }]} />
        ) : (
          <p className="muted">{t("analytics.noData")}</p>
        )}
      </Card>
      <Card title={t("analytics.batchPerformance")} tag={<DataTag kind="actual" />}>
        {perf.isLoading ? (
          <Loading />
        ) : (
          <>
            <p className="muted small">{t("analytics.selectCompare")}</p>
            <Table
              rows={perf.data?.batches || []}
              rowKey={(r) => r.batch_id}
              empty={<EmptyState icon="📈" title={t("empty.batches")} action={<LinkButton to="/farm">{t("batch.create")}</LinkButton>} />}
              columns={[
                {
                  key: "sel",
                  label: "",
                  render: (r) => (
                    <input
                      type="checkbox"
                      aria-label={t("analytics.compareBatch", { code: r.code })}
                      checked={compare.includes(r.batch_id)}
                      onChange={(e) => setCompare(e.target.checked ? [...compare, r.batch_id].slice(-6) : compare.filter((x) => x !== r.batch_id))}
                    />
                  ),
                },
                { key: "code", label: t("batch.code") },
                { key: "shed", label: t("record.shed") },
                { key: "status", label: t("common.status"), render: (r) => <StatusBadge s={r.status} /> },
                { key: "chicks_placed", label: t("batch.chicks"), align: "right", render: (r) => fmt.int(r.chicks_placed) },
                { key: "mortality_pct", label: t("stat.mortalityPct"), align: "right", render: (r) => fmt.pct(r.mortality_pct) },
                { key: "feed", label: t("stat.consumed"), align: "right", render: (r) => fmt.kg(r.feed_consumed_kg) },
                { key: "avg_weight_kg", label: t("stat.avgWeight"), align: "right", render: (r) => fmt.kg(r.avg_weight_kg) },
                { key: "fcr", label: "FCR", align: "right", render: (r) => (r.fcr ? <>{fmt.num(r.fcr, 2)} {r.fcr_basis === "estimated" && <DataTag kind="estimated" />}</> : "—") },
                ...(fin ? [{ key: "profit", label: t("fin.profit"), align: "right" as const, render: (r: PerfRow) => fmt.money0(r.profit) }] : []),
              ]}
            />
          </>
        )}
      </Card>
      {compare.length >= 2 && (
        <Card title={t("analytics.comparison")} tag={<DataTag kind="actual" />}>
          {cmp.isLoading ? (
            <Loading />
          ) : (
            <div className="table-wrap">
              <table className="table compare">
                <thead>
                  <tr>
                    <th>{t("analytics.measure")}</th>
                    {cmpRows.map((r) => (
                      <th key={String(r.batch_id)} className="num">
                        {String(r.code)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {cmpKeys.map((k) => (
                    <tr key={k}>
                      <th scope="row">{t(`cmp.${k}`) === `cmp.${k}` ? k.replace(/_/g, " ") : t(`cmp.${k}`)}</th>
                      {cmpRows.map((r) => (
                        <td key={String(r.batch_id)} className="num">
                          {r[k] === null || r[k] === undefined ? "—" : String(r[k])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
      <Card title={t("analytics.shedPerformance")} tag={<DataTag kind="actual" />}>
        <Table
          rows={perf.data?.sheds || []}
          rowKey={(r) => r.shed}
          empty={<p className="muted">{t("empty.records")}</p>}
          columns={[
            { key: "shed", label: t("record.shed") },
            { key: "batches", label: t("farm.tab.batches"), align: "right" },
            { key: "chicks_placed", label: t("batch.chicks"), align: "right", render: (r) => fmt.int(r.chicks_placed) },
            { key: "mortality", label: t("stat.mortalityTotal"), align: "right", render: (r) => fmt.int(r.mortality) },
            { key: "mortality_pct", label: t("stat.mortalityPct"), align: "right", render: (r) => fmt.pct(r.mortality_pct) },
          ]}
        />
      </Card>
    </>
  );
}

/* ------------------------------------------------------------------ AI farm assistant */

/* ------------------------------------------------------------------ IoT sensors */

interface Sensor {
  id: number;
  shed_id: number | null;
  name: string;
  sensor_type: string;
  hardware_id: string | null;
  status: string;
  reporting_interval_seconds: number | null;
  last_seen_at: string | null;
  last_reading: Record<string, string> | null;
  battery_pct: string | null;
  firmware_version: string | null;
  connectivity: string;
}

export function SensorsPage() {
  const t = useT();
  const label = useEnumLabel();
  const { farm } = useFarm();
  const caps = farmCaps(farm);
  const qc = useQueryClient();
  const { data: meta } = useMeta();
  const { data = [], isLoading, error } = useQuery({ queryKey: ["sensors", farm?.id], queryFn: () => get<Sensor[]>(`/farms/${farm!.id}/sensors`), enabled: !!farm, refetchInterval: 60_000 });
  const { data: sheds = [] } = useQuery({ queryKey: ["sheds", farm?.id], queryFn: () => get<{ id: number; name: string }[]>(`/farms/${farm!.id}/sheds`), enabled: !!farm });
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ name: "", sensor_type: "temp_humidity", shed_id: "", hardware_id: "", reporting_interval_seconds: "" });
  const [key, setKey] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [readings, setReadings] = useState<Sensor | null>(null);
  const rq = useQuery({
    queryKey: ["readings", readings?.id],
    queryFn: () => get<{ readings: { metric: string; value: string; measured_at: string }[]; gaps: { from: string; to: string }[] }>(`/farms/${farm!.id}/sensors/${readings!.id}/readings?hours=24`),
    enabled: !!readings,
  });
  if (!farm) return <EmptyState icon="🏡" title={t("empty.farms")} />;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      const r = await post<Sensor & { device_key: string }>(`/farms/${farm.id}/sensors`, clean({ ...f, shed_id: f.shed_id ? Number(f.shed_id) : "", reporting_interval_seconds: f.reporting_interval_seconds ? Number(f.reporting_interval_seconds) : "" }));
      setKey(r.device_key);
      qc.invalidateQueries({ queryKey: ["sensors", farm.id] });
    } catch (e) {
      setErr(e);
    }
  };
  const rotate = async (s: Sensor) => {
    if (!window.confirm(t("iot.rotateConfirm"))) return;
    try {
      const r = await post<{ device_key: string }>(`/farms/${farm.id}/sensors/${s.id}/rotate-key`);
      setKey(r.device_key);
      setOpen(true);
    } catch (e) {
      setErr(e);
    }
  };
  const shedName = (id: number | null) => sheds.find((s) => s.id === id)?.name || t("equipment.farmWide");
  return (
    <>
      <PageHeader title={t("nav.sensors")} subtitle={farm.name} actions={caps.manage && <Button size="lg" onClick={() => { setKey(null); setOpen(true); }}><Icon e="➕" /> {t("iot.connect")}</Button>} />
      <Notice>{t("iot.explain")}</Notice>
      <ErrorBox error={error || err} />
      {isLoading ? (
        <Loading />
      ) : !data.length ? (
        <EmptyState icon="📡" title={t("empty.sensors")} body={t("empty.sensorsBody")} action={caps.manage && <Button onClick={() => setOpen(true)}>{t("iot.connect")}</Button>} />
      ) : (
        <Table
          rows={data}
          rowKey={(s) => s.id}
          onRowClick={setReadings}
          columns={[
            { key: "name", label: t("iot.name") },
            { key: "sensor_type", label: t("iot.type"), render: (s) => label(s.sensor_type) },
            { key: "shed", label: t("record.shed"), render: (s) => shedName(s.shed_id) },
            { key: "connectivity", label: t("iot.connectivity"), render: (s) => <StatusBadge s={s.connectivity} /> },
            { key: "last_seen_at", label: t("iot.lastSeen"), render: (s) => fmt.ago(s.last_seen_at) },
            { key: "last_reading", label: t("iot.lastReading"), render: (s) => (s.last_reading ? Object.entries(s.last_reading).filter(([k]) => k !== "measured_at").map(([k, v]) => `${label(k)}: ${v}`).join(" · ") : "—") },
            { key: "battery_pct", label: t("iot.battery"), align: "right", render: (s) => (s.battery_pct ? `${fmt.num(s.battery_pct)}%` : "—") },
            ...(caps.manage ? [{ key: "act", label: "", render: (s: Sensor) => <Button size="sm" variant="ghost" onClick={(e) => { e.stopPropagation(); rotate(s); }}>{t("iot.rotate")}</Button> }] : []),
          ]}
        />
      )}
      <Modal open={open} onClose={() => { setOpen(false); setKey(null); }} title={t("iot.connect")}>
        {key ? (
          <div className="form">
            <Notice tone="warn">{t("iot.keyOnce")}</Notice>
            <code className="secret">{key}</code>
            <Button variant="secondary" onClick={() => navigator.clipboard?.writeText(key)}>{t("iot.copy")}</Button>
            <p className="muted small">{t("iot.howToSend")}</p>
            <pre className="code">{`POST /api/v1/iot/ingest\nX-Device-Key: <key>\n{"readings":[{"metric":"temperature_c","value":29.5,"measured_at":"2026-01-01T10:00:00Z"}]}`}</pre>
            <Button onClick={() => { setOpen(false); setKey(null); }}>{t("common.done")}</Button>
          </div>
        ) : (
          <form onSubmit={submit} className="form">
            <Field label={t("iot.name")} required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
            <Select label={t("iot.type")} value={f.sensor_type} onChange={(e) => setF({ ...f, sensor_type: e.target.value })} options={(meta?.sensor_types || []).map((x) => ({ value: x, label: label(x) }))} />
            <Select label={t("record.shed")} value={f.shed_id} onChange={(e) => setF({ ...f, shed_id: e.target.value })} placeholder={t("equipment.farmWide")} options={sheds.map((s) => ({ value: s.id, label: s.name }))} />
            <Field label={t("iot.hardwareId")} value={f.hardware_id} onChange={(e) => setF({ ...f, hardware_id: e.target.value })} hint={t("iot.hardwareHint")} />
            <Field label={t("iot.interval")} type="number" min="1" value={f.reporting_interval_seconds} onChange={(e) => setF({ ...f, reporting_interval_seconds: e.target.value })} />
            <ErrorBox error={err} />
            <Button type="submit" size="lg">{t("iot.register")}</Button>
          </form>
        )}
      </Modal>
      <Modal open={!!readings} onClose={() => setReadings(null)} title={readings?.name || ""} wide>
        {rq.isLoading ? (
          <Loading />
        ) : !rq.data?.readings.length ? (
          <p className="muted">{t("iot.noReadings")}</p>
        ) : (
          <>
            {Array.from(new Set(rq.data.readings.map((r) => r.metric))).map((m) => (
              <div key={m}>
                <h3>
                  {label(m)} <DataTag kind="actual" />
                </h3>
                <LineChart ariaLabel={label(m)} series={[{ name: label(m), color: "var(--c-primary)", points: rq.data!.readings.filter((r) => r.metric === m).map((r) => ({ label: fmt.dateTime(r.measured_at), value: Number(r.value) })) }]} />
              </div>
            ))}
            {rq.data.gaps.length > 0 && (
              <Notice tone="warn">
                {t("iot.gaps", { n: rq.data.gaps.length })}: {rq.data.gaps.slice(0, 5).map((g) => `${fmt.dateTime(g.from)} → ${fmt.dateTime(g.to)}`).join("; ")}
              </Notice>
            )}
          </>
        )}
      </Modal>
    </>
  );
}
