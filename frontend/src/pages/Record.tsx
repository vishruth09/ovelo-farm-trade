import { useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Check, DataTag, EmptyState, ErrorBox, Field, LinkButton, Loading, Notice, PageHeader, Select, StatusBadge, Table, Tabs, TextArea } from "../components/ui";
import { Icon } from "../components/Icon";
import { useEnumLabel, useT } from "../i18n";
import { api, get, post } from "../lib/api";
import { farmCaps, useFarm, useMeta, useSheds } from "../lib/farm";
import { fmt, today } from "../lib/format";
import { enqueue, type OpType, type QueuedOp } from "../lib/offline";
import type { Shed } from "../lib/types";

type Kind = "mortality" | "feed" | "water" | "environment" | "weight" | "cleaning" | "birds" | "photo";

interface TodayStatus {
  date: string;
  sheds: { shed_id: number; shed_name: string; batch_id: number | null; batch_code: string | null; recorded: Record<string, boolean> }[];
}

export function RecordPage() {
  const t = useT();
  const { farm } = useFarm();
  const caps = farmCaps(farm);
  const [params, setParams] = useSearchParams();
  const { data: sheds, isLoading } = useSheds(farm?.id ?? null);
  const active = (sheds || []).filter((s) => s.status === "active");
  const [shedId, setShedId] = useState<number | null>(null);
  const [kind, setKind] = useState<Kind>("mortality");
  const [last, setLast] = useState<QueuedOp | null>(null);
  const voice = params.get("voice") === "1";
  const qc = useQueryClient();
  const { data: todayStatus } = useQuery({
    queryKey: ["today", farm?.id],
    queryFn: () => get<TodayStatus>(`/farms/${farm!.id}/operations/today`),
    enabled: !!farm,
  });

  useEffect(() => {
    if (!shedId && active.length) setShedId((active.find((s) => s.current_batch) || active[0]).id);
  }, [active, shedId]);

  if (!farm) return <EmptyState icon="🏡" title={t("empty.farms")} action={<LinkButton to="/farms/new">{t("farm.create")}</LinkButton>} />;
  if (!caps.ops) return <Notice tone="warn">{t("perm.noOps")}</Notice>;
  if (isLoading) return <Loading />;
  if (!active.length) return <EmptyState icon="🏚️" title={t("empty.sheds")} action={caps.manage ? <LinkButton to="/farm">{t("shed.add")}</LinkButton> : null} />;

  const shed = active.find((s) => s.id === shedId) || active[0];
  const status = todayStatus?.sheds.find((s) => s.shed_id === shed.id);

  const save = async (op_type: OpType, payload: Record<string, unknown>, label: string) => {
    const res = await enqueue({ op_type, farm_id: farm.id, payload: { shed_id: shed.id, ...payload }, label: `${shed.name}: ${label}` });
    setLast(res);
    qc.invalidateQueries({ queryKey: ["today", farm.id] });
    qc.invalidateQueries({ queryKey: ["dashboard"] });
    qc.invalidateQueries({ queryKey: ["history"] });
    return res;
  };

  return (
    <>
      <PageHeader
        title={t("record.title")}
        subtitle={fmt.date(today())}
        actions={
          <Button variant={voice ? "primary" : "secondary"} size="lg" onClick={() => setParams(voice ? {} : { voice: "1" })}>
            <Icon e="🎤" /> {t("record.voice")}
          </Button>
        }
      />
      {voice && <VoicePanel farmId={farm.id} onDone={() => setParams({})} />}

      <div className="shed-pick" role="radiogroup" aria-label={t("record.chooseShed")}>
        {active.map((s) => (
          <button key={s.id} role="radio" aria-checked={s.id === shed.id} className={`chip ${s.id === shed.id ? "selected" : ""}`} onClick={() => setShedId(s.id)}>
            {s.name}
            {s.current_batch ? <small>{s.current_batch.code}</small> : <small>{t("shed.empty")}</small>}
          </button>
        ))}
      </div>

      {!shed.current_batch && <Notice tone="warn">{t("record.noBatch")}</Notice>}

      {status && (
        <div className="today-checks" aria-label={t("record.todayStatus")}>
          {(["mortality", "feed", "water", "environment", "cleaning", "weight"] as const).map((k) => (
            <span key={k} className={`check-pill ${status.recorded[k] ? "done" : ""}`}>
              {status.recorded[k] ? <Icon e="✓" size={16} /> : "○"} {t(`record.kind.${k}`)}
            </span>
          ))}
        </div>
      )}

      <Tabs<Kind>
        value={kind}
        onChange={setKind}
        tabs={(["mortality", "feed", "water", "environment", "weight", "cleaning", "birds", "photo"] as Kind[]).map((k) => ({ id: k, label: t(`record.kind.${k}`) }))}
      />

      {last && <SaveStatus op={last} />}

      <Card>
        {kind === "mortality" && <MortalityForm save={save} />}
        {kind === "feed" && <FeedForm save={save} />}
        {kind === "water" && <WaterForm save={save} />}
        {kind === "environment" && <EnvironmentForm save={save} />}
        {kind === "weight" && <WeightForm save={save} />}
        {kind === "cleaning" && <CleaningForm save={save} />}
        {kind === "birds" && <BirdsForm save={save} />}
        {kind === "photo" && <PhotoForm shed={shed} />}
      </Card>

      {kind !== "photo" && <History farmId={farm.id} kind={kind} shedId={shed.id} />}
    </>
  );
}

type SaveFn = (op: OpType, payload: Record<string, unknown>, label: string) => Promise<QueuedOp>;

function SaveStatus({ op }: { op: QueuedOp }) {
  const t = useT();
  return (
    <div className={`save-status save-${op.status}`} role="status" aria-live="polite">
      <strong>{op.status === "synced" ? <Icon e="✓" /> : op.status === "failed" ? <Icon e="✕" /> : <Icon e="⏳" />}</strong> {op.label} — <StatusBadge s={op.status} />
      {op.status === "pending" && <span className="muted small"> {t("sync.willRetry")}</span>}
      {op.status === "failed" && <span className="field-error"> {op.error}</span>}
    </div>
  );
}

function MortalityForm({ save }: { save: SaveFn }) {
  const t = useT();
  const [custom, setCustom] = useState("");
  const [more, setMore] = useState(false);
  const [cause, setCause] = useState("");
  const [obs, setObs] = useState("");
  const [busy, setBusy] = useState<number | null>(null);
  const record = async (n: number) => {
    if (!Number.isInteger(n) || n <= 0) return;
    setBusy(n);
    await save("mortality", { count: n, source: more ? "manual" : "one_tap", cause: cause || null, observations: obs || null }, t("record.mortalitySaved", { n }));
    setBusy(null);
    setCustom("");
    setCause("");
    setObs("");
  };
  return (
    <div>
      <h2 className="form-title">{t("record.mortalityQ")}</h2>
      <div className="one-tap" role="group" aria-label={t("record.kind.mortality")}>
        {[1, 5, 10, 20].map((n) => (
          <button key={n} className="tap-btn" onClick={() => record(n)} disabled={busy !== null} aria-label={t("record.recordDeaths", { n })}>
            {busy === n ? <span className="spinner" /> : n}
          </button>
        ))}
      </div>
      <form
        className="inline-form"
        onSubmit={(e) => {
          e.preventDefault();
          record(Number(custom));
        }}
      >
        <Field label={t("record.custom")} type="number" min={1} inputMode="numeric" value={custom} onChange={(e) => setCustom(e.target.value)} />
        <Button type="submit" size="lg" disabled={!custom}>
          {t("common.save")}
        </Button>
      </form>
      <Check label={t("record.addDetails")} checked={more} onChange={(e) => setMore(e.target.checked)} />
      {more && (
        <div className="form-grid">
          <Field label={t("record.cause")} value={cause} onChange={(e) => setCause(e.target.value)} hint={t("record.causeHint")} />
          <TextArea label={t("record.observations")} value={obs} onChange={(e) => setObs(e.target.value)} />
        </div>
      )}
    </div>
  );
}

function FeedForm({ save }: { save: SaveFn }) {
  const t = useT();
  const { farm } = useFarm();
  const [f, setF] = useState({ entry_type: "consumed", quantity_kg: "", feed_type: "", lot_number: "", unit_cost: "", company_supplied: false, inventory_item_id: "" });
  const { data: items = [] } = useQuery({
    queryKey: ["inventory", farm?.id],
    queryFn: () => get<{ id: number; name: string; category: string; unit: string; quantity_on_hand: string }[]>(`/farms/${farm!.id}/inventory`),
    enabled: !!farm && farmCaps(farm).manage,
  });
  const feedItems = items.filter((i) => i.category === "feed");
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    await save(
      "feed",
      {
        entry_type: f.entry_type, quantity_kg: f.quantity_kg, feed_type: f.feed_type || null, lot_number: f.lot_number || null,
        unit_cost: f.unit_cost || null, company_supplied: f.company_supplied, inventory_item_id: f.inventory_item_id ? Number(f.inventory_item_id) : null,
      },
      t("record.feedSaved", { kg: f.quantity_kg, type: t(`enum.${f.entry_type}`) }),
    );
    setF({ ...f, quantity_kg: "" });
  };
  return (
    <form onSubmit={submit} className="form">
      <div className="seg" role="radiogroup" aria-label={t("record.feedEntry")}>
        {["consumed", "received"].map((x) => (
          <button type="button" key={x} role="radio" aria-checked={f.entry_type === x} className={`seg-btn ${f.entry_type === x ? "selected" : ""}`} onClick={() => setF({ ...f, entry_type: x })}>
            {t(`enum.${x}`)}
          </button>
        ))}
      </div>
      <Field label={t("record.quantityKg")} type="number" step="0.001" min="0.001" inputMode="decimal" required value={f.quantity_kg} onChange={(e) => setF({ ...f, quantity_kg: e.target.value })} />
      <div className="quick-add">
        {[25, 50, 100].map((kg) => (
          <button type="button" key={kg} className="chip" onClick={() => setF({ ...f, quantity_kg: String(Number(f.quantity_kg || 0) + kg) })}>
            +{kg} kg
          </button>
        ))}
      </div>
      {f.entry_type === "received" && (
        <div className="form-grid">
          <Field label={t("record.feedType")} value={f.feed_type} onChange={(e) => setF({ ...f, feed_type: e.target.value })} placeholder={t("record.feedTypeEg")} />
          <Field label={t("record.lot")} value={f.lot_number} onChange={(e) => setF({ ...f, lot_number: e.target.value })} />
          <Field label={t("record.unitCost")} type="number" step="0.01" min="0" value={f.unit_cost} onChange={(e) => setF({ ...f, unit_cost: e.target.value })} />
          <Check label={t("record.companySupplied")} checked={f.company_supplied} onChange={(e) => setF({ ...f, company_supplied: e.target.checked })} />
        </div>
      )}
      {feedItems.length > 0 && (
        <Select
          label={t("record.inventoryLink")}
          value={f.inventory_item_id}
          onChange={(e) => setF({ ...f, inventory_item_id: e.target.value })}
          placeholder={t("common.none")}
          options={feedItems.map((i) => ({ value: i.id, label: `${i.name} (${fmt.num(i.quantity_on_hand)} ${i.unit})` }))}
          hint={t("record.inventoryHint")}
        />
      )}
      <Button type="submit" size="lg">
        {t("common.save")}
      </Button>
    </form>
  );
}

function WaterForm({ save }: { save: SaveFn }) {
  const t = useT();
  const label = useEnumLabel();
  const { data: meta } = useMeta();
  const [f, setF] = useState({ availability: "ok", consumption_litres: "", line_cleaned: false, issue: "none", notes: "" });
  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
    await save("water", { ...f, consumption_litres: f.consumption_litres || null, notes: f.notes || null }, t("record.waterSaved"));
    setF({ availability: "ok", consumption_litres: "", line_cleaned: false, issue: "none", notes: "" });
  };
  return (
    <form onSubmit={submit} className="form">
      <p className="form-label">{t("record.waterAvailable")}</p>
      <div className="seg" role="radiogroup" aria-label={t("record.waterAvailable")}>
        {["ok", "low", "none"].map((x) => (
          <button type="button" key={x} role="radio" aria-checked={f.availability === x} className={`seg-btn ${f.availability === x ? "selected" : ""} seg-${x}`} onClick={() => setF({ ...f, availability: x })}>
            {t(`record.water.${x}`)}
          </button>
        ))}
      </div>
      <Field label={t("record.waterLitres")} type="number" min="0" step="0.1" inputMode="decimal" value={f.consumption_litres} onChange={(e) => setF({ ...f, consumption_litres: e.target.value })} />
      <Check label={t("record.lineCleaned")} checked={f.line_cleaned} onChange={(e) => setF({ ...f, line_cleaned: e.target.checked })} />
      <Select label={t("record.waterIssue")} value={f.issue} onChange={(e) => setF({ ...f, issue: e.target.value })} options={(meta?.water_issues || ["none"]).map((x) => ({ value: x, label: label(x) }))} />
      {f.issue !== "none" && <TextArea label={t("common.notes")} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />}
      <Button type="submit" size="lg">
        {t("common.save")}
      </Button>
    </form>
  );
}

function EnvironmentForm({ save }: { save: SaveFn }) {
  const t = useT();
  const [f, setF] = useState({ temperature_c: "", humidity_pct: "", ammonia_ppm: "" });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    await save(
      "environment",
      { temperature_c: f.temperature_c || null, humidity_pct: f.humidity_pct || null, ammonia_ppm: f.ammonia_ppm || null, measured_at: new Date().toISOString() },
      t("record.envSaved"),
    );
    setF({ temperature_c: "", humidity_pct: "", ammonia_ppm: "" });
  };
  return (
    <form onSubmit={submit} className="form">
      <div className="form-grid">
        <Field label={t("record.temperature")} type="number" step="0.1" min="-30" max="70" inputMode="decimal" value={f.temperature_c} onChange={(e) => setF({ ...f, temperature_c: e.target.value })} />
        <Field label={t("record.humidity")} type="number" step="0.1" min="0" max="100" inputMode="decimal" value={f.humidity_pct} onChange={(e) => setF({ ...f, humidity_pct: e.target.value })} />
        <Field label={t("record.ammonia")} type="number" step="0.1" min="0" inputMode="decimal" value={f.ammonia_ppm} onChange={(e) => setF({ ...f, ammonia_ppm: e.target.value })} />
      </div>
      <Button type="submit" size="lg" disabled={!f.temperature_c && !f.humidity_pct && !f.ammonia_ppm}>
        {t("common.save")}
      </Button>
      <p className="muted small">{t("record.envHint")}</p>
    </form>
  );
}

function WeightForm({ save }: { save: SaveFn }) {
  const t = useT();
  const [f, setF] = useState({ sample_size: "", total_weight_kg: "" });
  const avg = Number(f.sample_size) > 0 && Number(f.total_weight_kg) > 0 ? Number(f.total_weight_kg) / Number(f.sample_size) : null;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    await save("weight", { sample_size: Number(f.sample_size), total_weight_kg: f.total_weight_kg }, t("record.weightSaved", { avg: avg?.toFixed(3) }));
    setF({ sample_size: "", total_weight_kg: "" });
  };
  return (
    <form onSubmit={submit} className="form">
      <div className="form-grid">
        <Field label={t("record.sampleSize")} type="number" min="1" inputMode="numeric" required value={f.sample_size} onChange={(e) => setF({ ...f, sample_size: e.target.value })} />
        <Field label={t("record.totalWeight")} type="number" min="0.001" step="0.001" inputMode="decimal" required value={f.total_weight_kg} onChange={(e) => setF({ ...f, total_weight_kg: e.target.value })} />
      </div>
      {avg !== null && (
        <p className="big-number">
          {t("record.average")}: <strong>{avg.toFixed(3)} kg</strong> <DataTag kind="actual" />
        </p>
      )}
      <Button type="submit" size="lg">
        {t("common.save")}
      </Button>
    </form>
  );
}

function CleaningForm({ save }: { save: SaveFn }) {
  const t = useT();
  const label = useEnumLabel();
  const { data: meta } = useMeta();
  const [done, setDone] = useState<Record<string, boolean>>({});
  const mark = async (area: string) => {
    const r = await save("cleaning", { area, source: "one_tap" }, t("record.cleaningSaved", { area: label(area) }));
    if (r.status !== "failed") setDone((d) => ({ ...d, [area]: true }));
  };
  return (
    <div>
      <h2 className="form-title">{t("record.cleaningQ")}</h2>
      <ul className="cleaning-list">
        {(meta?.cleaning_areas || []).map((a) => (
          <li key={a}>
            <span>{label(a)}</span>
            <Button size="lg" variant={done[a] ? "success" : "secondary"} onClick={() => mark(a)} disabled={done[a]}>
              {done[a] ? <><Icon e="✓" /> {t("record.done")}</> : t("record.done")}
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function BirdsForm({ save }: { save: SaveFn }) {
  const t = useT();
  const label = useEnumLabel();
  const [f, setF] = useState({ event_type: "cull", quantity: "", total_weight_kg: "", notes: "" });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    await save("birds", { event_type: f.event_type, quantity: Number(f.quantity), total_weight_kg: f.total_weight_kg || null, notes: f.notes || null }, `${label(f.event_type)}: ${f.quantity}`);
    setF({ ...f, quantity: "", total_weight_kg: "", notes: "" });
  };
  return (
    <form onSubmit={submit} className="form">
      <Select
        label={t("record.birdEvent")}
        value={f.event_type}
        onChange={(e) => setF({ ...f, event_type: e.target.value })}
        options={["cull", "sale", "transfer_in", "transfer_out", "adjustment_in", "adjustment_out"].map((x) => ({ value: x, label: label(x) }))}
        hint={t("record.birdSaleHint")}
      />
      <div className="form-grid">
        <Field label={t("record.birdCount")} type="number" min="1" required value={f.quantity} onChange={(e) => setF({ ...f, quantity: e.target.value })} />
        <Field label={t("record.totalWeight")} type="number" min="0" step="0.001" value={f.total_weight_kg} onChange={(e) => setF({ ...f, total_weight_kg: e.target.value })} />
      </div>
      <TextArea label={t("common.notes")} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />
      <Button type="submit" size="lg">
        {t("common.save")}
      </Button>
    </form>
  );
}

export function PhotoForm({ shed, entityType, entityId }: { shed?: Shed; entityType?: string; entityId?: number }) {
  const t = useT();
  const fileRef = useRef<HTMLInputElement>(null);
  const [desc, setDesc] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const target = entityType && entityId ? { type: entityType, id: entityId } : shed?.current_batch ? { type: "batch", id: shed.current_batch.id } : shed ? { type: "shed", id: shed.id } : null;
  const upload = async (file: File) => {
    if (!target) return;
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("entity_type", target.type);
      form.append("entity_id", String(target.id));
      form.append("kind", "photo");
      if (desc) form.append("description", desc);
      await api("/documents", { method: "POST", form });
      setMsg(t("photo.saved"));
      setDesc("");
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };
  return (
    <div className="form">
      <TextArea label={t("photo.description")} value={desc} onChange={(e) => setDesc(e.target.value)} />
      <input ref={fileRef} type="file" accept="image/*" capture="environment" className="sr-only" id="photo-input" onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
      <label htmlFor="photo-input" className="btn btn-primary btn-lg">
        {busy ? <span className="spinner" /> : <Icon e="📷" />} {t("photo.take")}
      </label>
      <p className="muted small">{t("photo.note")}</p>
      {msg && <Notice tone="success">{msg}</Notice>}
      <ErrorBox error={err} />
    </div>
  );
}

function History({ farmId, kind, shedId }: { farmId: number; kind: Exclude<Kind, "photo">; shedId: number }) {
  const t = useT();
  const label = useEnumLabel();
  const { data, isLoading } = useQuery({
    queryKey: ["history", farmId, kind, shedId],
    queryFn: () => get<Record<string, unknown>[]>(`/farms/${farmId}/${kind}?shed_id=${shedId}&limit=20`),
  });
  const cols: Record<string, { key: string; label: string; render?: (r: Record<string, unknown>) => string }[]> = {
    mortality: [{ key: "count", label: t("record.deaths") }, { key: "cause", label: t("record.cause") }],
    feed: [{ key: "entry_type", label: t("record.feedEntry"), render: (r) => label(String(r.entry_type)) }, { key: "quantity_kg", label: "kg", render: (r) => fmt.num(r.quantity_kg as string) }],
    water: [{ key: "availability", label: t("record.waterAvailable"), render: (r) => label(String(r.availability)) }, { key: "consumption_litres", label: "L", render: (r) => fmt.num(r.consumption_litres as string) }, { key: "issue", label: t("record.waterIssue"), render: (r) => label(String(r.issue)) }],
    environment: [{ key: "temperature_c", label: "°C", render: (r) => fmt.num(r.temperature_c as string) }, { key: "humidity_pct", label: "%RH", render: (r) => fmt.num(r.humidity_pct as string) }],
    weight: [{ key: "sample_size", label: t("record.sampleSize") }, { key: "average_weight_kg", label: t("record.average"), render: (r) => fmt.kg(r.average_weight_kg as string) }],
    cleaning: [{ key: "area", label: t("record.area"), render: (r) => label(String(r.area)) }],
    birds: [{ key: "event_type", label: t("record.birdEvent"), render: (r) => label(String(r.event_type)) }, { key: "quantity", label: t("record.birdCount") }],
  };
  return (
    <Card title={t("record.recent")}>
      {isLoading ? (
        <Loading />
      ) : (
        <Table
          rows={data || []}
          rowKey={(r) => r.id as number}
          empty={<p className="muted">{t("empty.records")}</p>}
          columns={[
            { key: "record_date", label: t("common.date"), render: (r) => fmt.date(r.record_date as string) },
            ...cols[kind].map((c) => ({ ...c, render: c.render || ((r: Record<string, unknown>) => String(r[c.key] ?? "—")) })),
            { key: "source", label: t("common.source"), render: (r) => label(String(r.source)) },
          ]}
        />
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------ voice → structured data with confirmation */

interface VoiceResult {
  event_id: number;
  intent: string | null;
  fields: Record<string, unknown>;
  confidence: Record<string, number>;
  missing: string[];
  warnings: string[];
  overall_confidence: number;
  requires_confirmation: boolean;
}

type SpeechRec = {
  lang: string;
  interimResults: boolean;
  onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
  onerror: (e: { error: string }) => void;
  onend: () => void;
  start: () => void;
  stop: () => void;
};

function getRecognizer(): SpeechRec | null {
  const W = window as unknown as { SpeechRecognition?: new () => SpeechRec; webkitSpeechRecognition?: new () => SpeechRec };
  const C = W.SpeechRecognition || W.webkitSpeechRecognition;
  return C ? new C() : null;
}

export function VoicePanel({ farmId, onDone }: { farmId: number; onDone: () => void }) {
  const t = useT();
  const label = useEnumLabel();
  const qc = useQueryClient();
  const { data: sheds = [] } = useSheds(farmId);
  const [text, setText] = useState("");
  const [listening, setListening] = useState(false);
  const [result, setResult] = useState<VoiceResult | null>(null);
  const [kind, setKind] = useState("mortality");
  const [fields, setFields] = useState<Record<string, unknown>>({});
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const recRef = useRef<SpeechRec | null>(null);
  const supported = !!getRecognizer();

  const listen = () => {
    const rec = getRecognizer();
    if (!rec) return;
    recRef.current = rec;
    rec.lang = "en-IN";
    rec.interimResults = false;
    rec.onresult = (e) => setText(Array.from(e.results).map((r) => r[0].transcript).join(" "));
    rec.onerror = (e) => setErr(new Error(t("voice.micError", { e: e.error })));
    rec.onend = () => setListening(false);
    setListening(true);
    rec.start();
  };

  const interpret = async () => {
    setBusy(true);
    setErr(null);
    setSaved(false);
    try {
      const r = await post<VoiceResult>("/ai/voice/interpret", { farm_id: farmId, transcript: text });
      setResult(r);
      setKind(r.intent || "mortality");
      setFields(r.fields);
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };

  const confirm = async () => {
    if (!result) return;
    setBusy(true);
    setErr(null);
    try {
      await post("/ai/voice/confirm", { farm_id: farmId, event_id: result.event_id, kind, payload: fields });
      setSaved(true);
      setResult(null);
      setText("");
      qc.invalidateQueries();
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };

  const conf = (k: string) => {
    const c = result?.confidence[k];
    if (c === undefined) return null;
    return <span className={`conf ${c >= 0.8 ? "hi" : c >= 0.5 ? "mid" : "lo"}`}>{t(c >= 0.8 ? "voice.sure" : c >= 0.5 ? "voice.check" : "voice.unsure")}</span>;
  };
  const editable = Object.keys(fields).filter((k) => k !== "shed_id" && k !== "record_date");

  return (
    <Card title={<><Icon e="🎤" /> {t("voice.title")}</>} className="voice-card" actions={<Button variant="ghost" onClick={onDone}>{t("common.close")}</Button>}>
      {saved && <Notice tone="success">{t("voice.saved")}</Notice>}
      {!result ? (
        <div className="form">
          <p className="muted">{t("voice.example")}</p>
          {supported && (
            <Button size="xl" variant={listening ? "danger" : "primary"} onClick={() => (listening ? recRef.current?.stop() : listen())}>
              {listening ? <><Icon e="⏹" /> {t("voice.stop")}</> : <><Icon e="🎤" /> {t("voice.speak")}</>}
            </Button>
          )}
          <TextArea label={supported ? t("voice.orType") : t("voice.type")} value={text} onChange={(e) => setText(e.target.value)} />
          <ErrorBox error={err} />
          <Button size="lg" onClick={interpret} disabled={text.trim().length < 2} loading={busy}>
            {t("voice.understand")}
          </Button>
        </div>
      ) : (
        <div className="form">
          <Notice tone="warn">
            <strong>{t("voice.confirmTitle")}</strong> {t("voice.confirmBody")} <DataTag kind="ai_interpretation" />
          </Notice>
          <p className="quote">“{text}”</p>
          {result.warnings.map((w) => (
            <Notice key={w} tone="warn">
              {w}
            </Notice>
          ))}
          <Select label={t("voice.recordType")} value={kind} onChange={(e) => setKind(e.target.value)} options={["mortality", "feed", "water", "environment", "weight", "cleaning", "maintenance"].map((k) => ({ value: k, label: t(`record.kind.${k}`) }))} />
          <div className="field-row">
            <Select
              label={<>{t("record.shed")} {conf("shed_id")}</>}
              value={String(fields.shed_id ?? "")}
              onChange={(e) => setFields({ ...fields, shed_id: e.target.value ? Number(e.target.value) : null })}
              placeholder={t("voice.chooseShed")}
              options={sheds.filter((s) => s.status === "active").map((s) => ({ value: s.id, label: s.name }))}
              error={result.missing.includes("shed_id") && !fields.shed_id ? t("voice.missing") : undefined}
            />
          </div>
          {"record_date" in fields && (
            <Field label={<>{t("common.date")} {conf("record_date")}</>} type="date" max={today()} value={String(fields.record_date)} onChange={(e) => setFields({ ...fields, record_date: e.target.value })} />
          )}
          {editable.map((k) => (
            <Field
              key={k}
              label={<>{label(k)} {conf(k)}</>}
              value={String(fields[k] ?? "")}
              onChange={(e) => setFields({ ...fields, [k]: e.target.value })}
              error={result.missing.includes(k) && !fields[k] ? t("voice.missing") : undefined}
            />
          ))}
          {result.missing
            .filter((k) => !(k in fields))
            .map((k) => (
              <Field key={k} label={label(k)} value="" error={t("voice.missing")} onChange={(e) => setFields({ ...fields, [k]: e.target.value })} />
            ))}
          <ErrorBox error={err} />
          <div className="btn-row">
            <Button size="lg" variant="success" onClick={confirm} loading={busy}>
              <Icon e="✓" /> {t("voice.confirmSave")}
            </Button>
            <Button size="lg" variant="ghost" onClick={() => setResult(null)}>
              {t("voice.retry")}
            </Button>
          </div>
        </div>
      )}
    </Card>
  );
}
