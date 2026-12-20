import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Check, EmptyState, ErrorBox, Field, LinkButton, Loading, Modal, Notice, PageHeader, PriorityBadge, Select, StatusBadge, Table, Tabs, TextArea, clean } from "../components/ui";
import { Icon } from "../components/Icon";
import { useEnumLabel, useT } from "../i18n";
import { get, patch, post, put } from "../lib/api";
import { farmCaps, useFarm, useMeta, useSheds } from "../lib/farm";
import { fmt, today } from "../lib/format";
import { enqueue } from "../lib/offline";
import type { Farm, Task } from "../lib/types";
import { PhotoForm } from "./Record";
import { Documents } from "./Shared";

function NeedFarm() {
  const t = useT();
  return <EmptyState icon="🏡" title={t("empty.farms")} action={<LinkButton to="/farms/new">{t("farm.create")}</LinkButton>} />;
}

/* ------------------------------------------------------------------ tasks */

interface Worker {
  id: number;
  user_id: number | null;
  full_name: string;
  phone: string | null;
  role_title: string | null;
  joined_on: string | null;
  is_active: boolean;
  shed_ids: number[];
}

const NEXT: Record<string, string[]> = { pending: ["in_progress", "cancelled"], in_progress: ["completed", "pending"], completed: ["verified", "in_progress"], verified: [], cancelled: [] };

export function TasksPage() {
  const t = useT();
  const label = useEnumLabel();
  const { farm } = useFarm();
  const caps = farmCaps(farm);
  const qc = useQueryClient();
  const [due, setDue] = useState<"today" | "overdue" | "upcoming" | "all">("today");
  const [taskParams, setTaskParams] = useSearchParams();
  const [open, setOpen] = useState(false);
  // dashboard "Add task" links here with ?new=1; open the form once the farm (and so the permission) is known
  useEffect(() => {
    if (taskParams.get("new") === "1" && caps.manage) {
      setOpen(true);
      setTaskParams({}, { replace: true });
    }
  }, [taskParams, caps.manage, setTaskParams]);
  const { data: tasks = [], isLoading, error } = useQuery({
    queryKey: ["tasks", farm?.id, due, caps.worker],
    queryFn: () => get<Task[]>(`/farms/${farm!.id}/tasks?${due !== "all" ? `due=${due}&` : ""}${caps.worker ? "mine=true" : ""}`),
    enabled: !!farm,
  });
  const { data: workers = [] } = useQuery({ queryKey: ["workers", farm?.id], queryFn: () => get<Worker[]>(`/farms/${farm!.id}/workers`), enabled: !!farm && caps.manage });
  const [err, setErr] = useState<unknown>(null);
  if (!farm) return <NeedFarm />;
  const move = async (task: Task, status: string) => {
    setErr(null);
    if (status === "verified" || status === "cancelled") {
      try {
        await post(`/farms/${farm.id}/tasks/${task.id}/status`, { status });
      } catch (e) {
        setErr(e);
      }
    } else {
      const r = await enqueue({ op_type: "task_status", farm_id: farm.id, payload: { task_id: task.id, status }, label: `${task.title} → ${label(status)}` });
      if (r.status === "failed") setErr(new Error(r.error));
    }
    qc.invalidateQueries({ queryKey: ["tasks"] });
  };
  const workerName = (id: number) => workers.find((w) => w.id === id)?.full_name || `#${id}`;
  return (
    <>
      <PageHeader title={t("nav.tasks")} subtitle={farm.name} actions={caps.manage && <Button size="lg" onClick={() => setOpen(true)}><Icon e="➕" /> {t("task.add")}</Button>} />
      <Tabs value={due} onChange={setDue} tabs={[{ id: "today", label: t("task.today") }, { id: "overdue", label: t("task.overdue") }, { id: "upcoming", label: t("task.upcoming") }, { id: "all", label: t("common.all") }]} />
      <ErrorBox error={error || err} />
      {isLoading ? (
        <Loading />
      ) : !tasks.length ? (
        <EmptyState icon="✅" title={t("empty.tasks")} action={caps.manage && <Button onClick={() => setOpen(true)}>{t("task.add")}</Button>} />
      ) : (
        <ul className="task-list">
          {tasks.map((task) => (
            <li key={task.id} className={`task-item status-${task.status}`}>
              <div>
                <strong>{task.title}</strong> <PriorityBadge p={task.priority} />
                <p className="muted small">
                  {label(task.category)} · {task.due_date ? fmt.date(task.due_date) : t("task.noDue")}
                  {task.recurrence !== "none" && <> · <Icon e="🔁" size={14} /> {label(task.recurrence)}</>}
                  {task.worker_ids.length > 0 && <> · <Icon e="👷" size={14} /> {task.worker_ids.map(workerName).join(", ")}</>}
                </p>
                {task.description && <p className="small">{task.description}</p>}
                <StatusBadge s={task.status} />
              </div>
              <div className="btn-col">
                {NEXT[task.status]
                  .filter((s) => (s === "verified" || s === "cancelled" ? caps.manage : caps.ops))
                  .map((s) => (
                    <Button key={s} size="sm" variant={s === "completed" || s === "verified" ? "success" : s === "cancelled" ? "ghost" : "secondary"} onClick={() => move(task, s)}>
                      {t(`task.to.${s}`)}
                    </Button>
                  ))}
              </div>
            </li>
          ))}
        </ul>
      )}
      <Modal open={open} onClose={() => setOpen(false)} title={t("task.add")}>
        <TaskForm farm={farm} workers={workers} onDone={() => { setOpen(false); qc.invalidateQueries({ queryKey: ["tasks"] }); }} />
      </Modal>
    </>
  );
}

function TaskForm({ farm, workers, onDone }: { farm: Farm; workers: Worker[]; onDone: () => void }) {
  const t = useT();
  const label = useEnumLabel();
  const { data: meta } = useMeta();
  const { data: sheds = [] } = useSheds(farm.id);
  const [f, setF] = useState({ title: "", description: "", category: "other", priority: "medium", shed_id: "", due_date: today(), recurrence: "none", worker_ids: [] as number[] });
  const [err, setErr] = useState<unknown>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await post(`/farms/${farm.id}/tasks`, clean({ ...f, shed_id: f.shed_id ? Number(f.shed_id) : "" }));
      onDone();
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <form onSubmit={submit} className="form">
      <Field label={t("task.title")} required value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
      <TextArea label={t("common.description")} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
      <div className="form-grid">
        <Select label={t("task.category")} value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} options={(meta?.task_categories || ["other"]).map((c) => ({ value: c, label: label(c) }))} />
        <Select label={t("task.priority")} value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })} options={["low", "medium", "high", "critical"].map((p) => ({ value: p, label: t(`priority.${p}`) }))} />
        <Select label={t("record.shed")} value={f.shed_id} onChange={(e) => setF({ ...f, shed_id: e.target.value })} placeholder={t("equipment.farmWide")} options={sheds.map((s) => ({ value: s.id, label: s.name }))} />
        <Field label={t("task.due")} type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} />
        <Select label={t("task.repeat")} value={f.recurrence} onChange={(e) => setF({ ...f, recurrence: e.target.value })} options={["none", "daily", "weekly"].map((r) => ({ value: r, label: label(r) }))} />
      </div>
      {workers.length > 0 && (
        <fieldset className="fieldset">
          <legend>{t("task.assign")}</legend>
          {workers
            .filter((w) => w.is_active)
            .map((w) => (
              <Check key={w.id} label={w.full_name} checked={f.worker_ids.includes(w.id)} onChange={(e) => setF({ ...f, worker_ids: e.target.checked ? [...f.worker_ids, w.id] : f.worker_ids.filter((x) => x !== w.id) })} />
            ))}
        </fieldset>
      )}
      <ErrorBox error={err} />
      <Button type="submit" size="lg">
        {t("common.save")}
      </Button>
    </form>
  );
}

/* ------------------------------------------------------------------ health & veterinary */

interface HealthRec {
  id: number;
  shed_id: number;
  batch_id: number | null;
  observed_on: string;
  symptoms: string | null;
  observations: string;
  affected_count: number | null;
  severity: string;
  status: string;
  follow_up_date: string | null;
}
interface VetRec {
  id: number;
  shed_id: number | null;
  visit_date: string;
  findings: string;
  diagnosis: string | null;
  recommendations: string | null;
  follow_up_date: string | null;
  follow_up_done: boolean;
}
interface MedRec {
  id: number;
  shed_id: number;
  kind: string;
  name: string;
  dosage: string | null;
  administered_on: string;
  quantity: string | null;
  unit: string | null;
  withdrawal_days: number | null;
  cost: string | null;
}

export function HealthPage() {
  const t = useT();
  const label = useEnumLabel();
  const { farm } = useFarm();
  const caps = farmCaps(farm);
  const qc = useQueryClient();
  const [params] = useSearchParams();
  const [tab, setTab] = useState<"health" | "vet" | "medicine">(params.get("new") === "vet" ? "vet" : "health");
  const [open, setOpen] = useState<null | "health" | "vet" | "medicine">(params.get("new") === "vet" ? "vet" : null);
  const { data: sheds = [] } = useSheds(farm?.id ?? null);
  const health = useQuery({ queryKey: ["health", farm?.id], queryFn: () => get<HealthRec[]>(`/farms/${farm!.id}/health`), enabled: !!farm });
  const vet = useQuery({ queryKey: ["vet", farm?.id], queryFn: () => get<VetRec[]>(`/farms/${farm!.id}/veterinary`), enabled: !!farm });
  const med = useQuery({ queryKey: ["medicine", farm?.id], queryFn: () => get<MedRec[]>(`/farms/${farm!.id}/medicine`), enabled: !!farm });
  const [err, setErr] = useState<unknown>(null);
  if (!farm) return <NeedFarm />;
  const shedName = (id: number | null) => sheds.find((s) => s.id === id)?.name || "—";
  const refresh = () => qc.invalidateQueries({ predicate: (q) => ["health", "vet", "medicine", "dashboard", "vet-dashboard"].includes(String(q.queryKey[0])) });
  const act = async (fn: () => Promise<unknown>) => {
    setErr(null);
    try {
      await fn();
      refresh();
    } catch (e) {
      setErr(e);
    }
  };
  const isVet = caps.vet;
  return (
    <>
      <PageHeader
        title={t("nav.health")}
        subtitle={farm.name}
        actions={
          <>
            {caps.ops && <Button onClick={() => setOpen("health")}><Icon e="➕" /> {t("health.addObservation")}</Button>}
            {isVet && <Button onClick={() => setOpen("vet")}><Icon e="➕" /> {t("vet.addVisit")}</Button>}
            {caps.health && <Button variant="secondary" onClick={() => setOpen("medicine")}><Icon e="💊" /> {t("health.addMedicine")}</Button>}
          </>
        }
      />
      <Notice>{t("health.aiNote")}</Notice>
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "health", label: t("health.observations") }, { id: "vet", label: t("health.vetRecords") }, { id: "medicine", label: t("health.medicine") }]} />
      <ErrorBox error={err} />
      {tab === "health" &&
        (health.isLoading ? (
          <Loading />
        ) : (
          <Table
            rows={health.data || []}
            rowKey={(r) => r.id}
            empty={<EmptyState icon="🩺" title={t("empty.health")} />}
            columns={[
              { key: "observed_on", label: t("common.date"), render: (r) => fmt.date(r.observed_on) },
              { key: "shed", label: t("record.shed"), render: (r) => shedName(r.shed_id) },
              { key: "severity", label: t("health.severity"), render: (r) => <PriorityBadge p={r.severity} /> },
              { key: "observations", label: t("record.observations"), render: (r) => <>{r.observations}{r.symptoms && <small className="muted"><br />{t("health.symptoms")}: {r.symptoms}</small>}</> },
              { key: "affected_count", label: t("health.affected"), align: "right", render: (r) => fmt.int(r.affected_count) },
              { key: "status", label: t("common.status"), render: (r) => <StatusBadge s={r.status} /> },
              {
                key: "act",
                label: "",
                render: (r) =>
                  caps.health && r.status !== "resolved" ? (
                    <div className="btn-row">
                      {r.status === "open" && <Button size="sm" variant="ghost" onClick={() => act(() => post(`/farms/${farm.id}/health/${r.id}/status`, { status: "monitoring" }))}>{t("health.monitor")}</Button>}
                      <Button size="sm" variant="secondary" onClick={() => act(() => post(`/farms/${farm.id}/health/${r.id}/status`, { status: "resolved" }))}>{t("health.resolve")}</Button>
                    </div>
                  ) : null,
              },
            ]}
          />
        ))}
      {tab === "vet" &&
        (vet.isLoading ? (
          <Loading />
        ) : (
          <Table
            rows={vet.data || []}
            rowKey={(r) => r.id}
            empty={<EmptyState icon="🩺" title={t("empty.vetRecords")} />}
            columns={[
              { key: "visit_date", label: t("common.date"), render: (r) => fmt.date(r.visit_date) },
              { key: "shed", label: t("record.shed"), render: (r) => shedName(r.shed_id) },
              { key: "findings", label: t("vet.findings") },
              { key: "diagnosis", label: t("vet.diagnosis"), render: (r) => (r.diagnosis ? <>{r.diagnosis} <small className="muted">({t("vet.byVet")})</small></> : "—") },
              { key: "recommendations", label: t("vet.recommendations"), render: (r) => r.recommendations || "—" },
              {
                key: "fu",
                label: t("vet.followUp"),
                render: (r) =>
                  r.follow_up_date ? (
                    r.follow_up_done ? (
                      <StatusBadge s="completed" />
                    ) : (
                      <>
                        {fmt.date(r.follow_up_date)}{" "}
                        {isVet && <Button size="sm" variant="ghost" onClick={() => act(() => post(`/farms/${farm.id}/veterinary/${r.id}/follow-up-done`))}>{t("vet.markDone")}</Button>}
                      </>
                    )
                  ) : (
                    "—"
                  ),
              },
            ]}
          />
        ))}
      {tab === "medicine" &&
        (med.isLoading ? (
          <Loading />
        ) : (
          <Table
            rows={med.data || []}
            rowKey={(r) => r.id}
            empty={<EmptyState icon="💊" title={t("empty.medicine")} />}
            columns={[
              { key: "administered_on", label: t("common.date"), render: (r) => fmt.date(r.administered_on) },
              { key: "shed", label: t("record.shed"), render: (r) => shedName(r.shed_id) },
              { key: "kind", label: t("health.kind"), render: (r) => label(r.kind) },
              { key: "name", label: t("health.medName") },
              { key: "dosage", label: t("health.dosage"), render: (r) => r.dosage || "—" },
              { key: "qty", label: t("inventory.quantity"), render: (r) => (r.quantity ? `${fmt.num(r.quantity)} ${r.unit || ""}` : "—") },
              { key: "withdrawal_days", label: t("health.withdrawal"), render: (r) => (r.withdrawal_days ? t("common.days", { n: r.withdrawal_days }) : "—") },
              { key: "cost", label: t("fin.amount"), align: "right", render: (r) => fmt.money(r.cost) },
            ]}
          />
        ))}
      <Modal open={open !== null} onClose={() => setOpen(null)} title={open === "vet" ? t("vet.addVisit") : open === "medicine" ? t("health.addMedicine") : t("health.addObservation")} wide>
        {open && <HealthForms kind={open} farm={farm} onDone={() => { setOpen(null); refresh(); }} />}
      </Modal>
    </>
  );
}

function HealthForms({ kind, farm, onDone }: { kind: "health" | "vet" | "medicine"; farm: Farm; onDone: () => void }) {
  const t = useT();
  const label = useEnumLabel();
  const { data: sheds = [] } = useSheds(farm.id);
  const [f, setF] = useState<Record<string, string>>({ shed_id: "", observed_on: today(), visit_date: today(), administered_on: today(), severity: "medium", kind: "medicine" });
  const [err, setErr] = useState<unknown>(null);
  const [savedId, setSavedId] = useState<number | null>(null);
  const b = (k: string) => ({ value: f[k] ?? "", onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      const shed = f.shed_id ? Number(f.shed_id) : "";
      let rec: { id: number };
      if (kind === "health")
        rec = await post(`/farms/${farm.id}/health`, clean({ shed_id: shed, observed_on: f.observed_on, symptoms: f.symptoms, observations: f.observations, affected_count: f.affected_count ? Number(f.affected_count) : "", severity: f.severity, follow_up_date: f.follow_up_date }));
      else if (kind === "vet")
        rec = await post(`/farms/${farm.id}/veterinary`, clean({ shed_id: shed, visit_date: f.visit_date, findings: f.findings, diagnosis: f.diagnosis, recommendations: f.recommendations, follow_up_date: f.follow_up_date }));
      else
        rec = await post(`/farms/${farm.id}/medicine`, clean({ shed_id: shed, kind: f.kind, name: f.name, dosage: f.dosage, route: f.route, administered_on: f.administered_on, quantity: f.quantity, unit: f.unit, withdrawal_days: f.withdrawal_days ? Number(f.withdrawal_days) : "", cost: f.cost, notes: f.notes }));
      if (kind === "medicine") onDone();
      else setSavedId(rec.id);
    } catch (e) {
      setErr(e);
    }
  };
  if (savedId)
    return (
      <div className="form">
        <Notice tone="success">{t("common.saved")}</Notice>
        <p>{t("health.attachPhotos")}</p>
        <PhotoForm entityType={kind === "health" ? "health_record" : "veterinary_record"} entityId={savedId} />
        <Button onClick={onDone}>{t("common.done")}</Button>
      </div>
    );
  return (
    <form onSubmit={submit} className="form">
      <Select label={t("record.shed")} required={kind !== "vet"} {...b("shed_id")} placeholder={t("common.choose")} options={sheds.map((s) => ({ value: s.id, label: s.name }))} />
      {kind === "health" && (
        <>
          <div className="form-grid">
            <Field label={t("common.date")} type="date" max={today()} {...b("observed_on")} />
            <Select label={t("health.severity")} {...b("severity")} options={["low", "medium", "high", "critical"].map((x) => ({ value: x, label: t(`priority.${x}`) }))} />
            <Field label={t("health.affected")} type="number" min="0" {...b("affected_count")} />
            <Field label={t("vet.followUp")} type="date" {...b("follow_up_date")} />
          </div>
          <TextArea label={t("health.symptoms")} {...b("symptoms")} />
          <TextArea label={t("record.observations")} required {...b("observations")} />
        </>
      )}
      {kind === "vet" && (
        <>
          <div className="form-grid">
            <Field label={t("common.date")} type="date" max={today()} {...b("visit_date")} />
            <Field label={t("vet.followUp")} type="date" {...b("follow_up_date")} />
          </div>
          <TextArea label={t("vet.findings")} required {...b("findings")} />
          <TextArea label={t("vet.diagnosis")} {...b("diagnosis")} hint={t("vet.diagnosisHint")} />
          <TextArea label={t("vet.recommendations")} {...b("recommendations")} />
        </>
      )}
      {kind === "medicine" && (
        <div className="form-grid">
          <Select label={t("health.kind")} {...b("kind")} options={["medicine", "vaccine", "supplement", "disinfectant"].map((x) => ({ value: x, label: label(x) }))} />
          <Field label={t("health.medName")} required {...b("name")} />
          <Field label={t("health.dosage")} {...b("dosage")} />
          <Field label={t("health.route")} {...b("route")} placeholder={t("health.routeEg")} />
          <Field label={t("common.date")} type="date" max={today()} {...b("administered_on")} />
          <Field label={t("inventory.quantity")} type="number" step="0.001" min="0" {...b("quantity")} />
          <Field label={t("inventory.unit")} {...b("unit")} />
          <Field label={t("health.withdrawal")} type="number" min="0" {...b("withdrawal_days")} />
          <Field label={t("fin.amount")} type="number" step="0.01" min="0" {...b("cost")} />
        </div>
      )}
      <ErrorBox error={err} />
      <Button type="submit" size="lg">
        {t("common.save")}
      </Button>
    </form>
  );
}

/* ------------------------------------------------------------------ maintenance workflow */

interface Issue {
  id: number;
  shed_id: number | null;
  equipment_id: number | null;
  title: string;
  description: string | null;
  priority: string;
  status: string;
  source: string;
  assigned_worker_id: number | null;
  cost: string | null;
  resolved_at: string | null;
  resolution_note: string | null;
  created_at: string;
  history: { from_status: string | null; to_status: string; note: string | null; created_at: string }[];
}

export function MaintenancePage() {
  const t = useT();
  const label = useEnumLabel();
  const { farm } = useFarm();
  const caps = farmCaps(farm);
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [status, setStatus] = useState<"open" | "resolved" | "all">("open");
  const [selected, setSelected] = useState<Issue | null>(null);
  const { data: sheds = [] } = useSheds(farm?.id ?? null);
  const { data = [], isLoading, error } = useQuery({ queryKey: ["maintenance", farm?.id], queryFn: () => get<Issue[]>(`/farms/${farm!.id}/maintenance`), enabled: !!farm });
  const { data: workers = [] } = useQuery({ queryKey: ["workers", farm?.id], queryFn: () => get<Worker[]>(`/farms/${farm!.id}/workers`), enabled: !!farm && caps.manage });
  const creating = params.get("new") === "1";
  if (!farm) return <NeedFarm />;
  const rows = data.filter((i) => (status === "all" ? true : status === "open" ? !["resolved", "closed"].includes(i.status) : ["resolved", "closed"].includes(i.status)));
  const shedName = (id: number | null) => sheds.find((s) => s.id === id)?.name || t("equipment.farmWide");
  return (
    <>
      <PageHeader title={t("nav.maintenance")} subtitle={farm.name} actions={caps.ops && <Button size="lg" onClick={() => setParams({ new: "1" })}><Icon e="⚠️" /> {t("maint.report")}</Button>} />
      <Tabs value={status} onChange={setStatus} tabs={[{ id: "open", label: t("maint.open") }, { id: "resolved", label: t("maint.resolved") }, { id: "all", label: t("common.all") }]} />
      <ErrorBox error={error} />
      {isLoading ? (
        <Loading />
      ) : !rows.length ? (
        <EmptyState icon="🔧" title={t("empty.maintenance")} />
      ) : (
        <Table
          rows={rows}
          rowKey={(i) => i.id}
          onRowClick={setSelected}
          columns={[
            { key: "title", label: t("maint.issue") },
            { key: "shed", label: t("record.shed"), render: (i) => shedName(i.shed_id) },
            { key: "priority", label: t("task.priority"), render: (i) => <PriorityBadge p={i.priority} /> },
            { key: "status", label: t("common.status"), render: (i) => <StatusBadge s={i.status} /> },
            { key: "source", label: t("common.source"), render: (i) => label(i.source) },
            { key: "created_at", label: t("maint.reported"), render: (i) => fmt.ago(i.created_at) },
            { key: "cost", label: t("maint.cost"), align: "right", render: (i) => fmt.money(i.cost) },
          ]}
        />
      )}
      <Modal open={creating} onClose={() => setParams({})} title={t("maint.report")}>
        <IssueForm farm={farm} onDone={() => { setParams({}); qc.invalidateQueries({ queryKey: ["maintenance", farm.id] }); }} />
      </Modal>
      <Modal open={!!selected} onClose={() => setSelected(null)} title={selected?.title || ""} wide>
        {selected && <IssueDetail farm={farm} issue={selected} workers={workers} onDone={() => { setSelected(null); qc.invalidateQueries({ queryKey: ["maintenance", farm.id] }); }} />}
      </Modal>
    </>
  );
}

function IssueForm({ farm, onDone }: { farm: Farm; onDone: () => void }) {
  const t = useT();
  const { data: sheds = [] } = useSheds(farm.id);
  const [f, setF] = useState({ title: "", description: "", shed_id: "", priority: "medium" });
  const [err, setErr] = useState<unknown>(null);
  const [created, setCreated] = useState<number | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    const payload = clean({ ...f, shed_id: f.shed_id ? Number(f.shed_id) : "", source: "manual" });
    if (!navigator.onLine) {
      await enqueue({ op_type: "maintenance", farm_id: farm.id, payload, label: f.title });
      return onDone();
    }
    try {
      const r = await post<{ id: number }>(`/farms/${farm.id}/maintenance`, payload);
      setCreated(r.id);
    } catch (e) {
      setErr(e);
    }
  };
  if (created)
    return (
      <div className="form">
        <Notice tone="success">{t("maint.reportedOk")}</Notice>
        <PhotoForm entityType="maintenance_issue" entityId={created} />
        <Button onClick={onDone}>{t("common.done")}</Button>
      </div>
    );
  return (
    <form onSubmit={submit} className="form">
      <Field label={t("maint.whatsWrong")} required value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder={t("maint.titleEg")} />
      <Select label={t("record.shed")} value={f.shed_id} onChange={(e) => setF({ ...f, shed_id: e.target.value })} placeholder={t("equipment.farmWide")} options={sheds.map((s) => ({ value: s.id, label: s.name }))} />
      <div className="seg" role="radiogroup" aria-label={t("task.priority")}>
        {["low", "medium", "high", "critical"].map((p) => (
          <button type="button" key={p} role="radio" aria-checked={f.priority === p} className={`seg-btn ${f.priority === p ? "selected" : ""}`} onClick={() => setF({ ...f, priority: p })}>
            {t(`priority.${p}`)}
          </button>
        ))}
      </div>
      <TextArea label={t("common.description")} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
      <ErrorBox error={err} />
      <Button type="submit" size="lg">
        {t("maint.submit")}
      </Button>
      <p className="muted small">{t("maint.photoAfter")}</p>
    </form>
  );
}

function IssueDetail({ farm, issue, workers, onDone }: { farm: Farm; issue: Issue; workers: Worker[]; onDone: () => void }) {
  const t = useT();
  const label = useEnumLabel();
  const caps = farmCaps(farm);
  const [f, setF] = useState({ assigned_worker_id: issue.assigned_worker_id ? String(issue.assigned_worker_id) : "", cost: issue.cost || "", note: "", record_expense: true });
  const [err, setErr] = useState<unknown>(null);
  const update = async (status?: string) => {
    setErr(null);
    try {
      await patch(`/farms/${farm.id}/maintenance/${issue.id}`, clean({
        status: status || "", assigned_worker_id: f.assigned_worker_id ? Number(f.assigned_worker_id) : "", cost: f.cost, note: f.note, record_expense: status === "resolved" && caps.finance ? f.record_expense : false,
      }));
      onDone();
    } catch (e) {
      setErr(e);
    }
  };
  const closed = ["resolved", "closed"].includes(issue.status);
  return (
    <div className="form">
      <p>
        <PriorityBadge p={issue.priority} /> <StatusBadge s={issue.status} /> · {label(issue.source)}
      </p>
      {issue.description && <p>{issue.description}</p>}
      <ol className="timeline">
        {issue.history.map((h, i) => (
          <li key={i}>
            <strong>{label(h.to_status)}</strong> <small className="muted">{fmt.dateTime(h.created_at)}</small>
            {h.note && <p className="small">{h.note}</p>}
          </li>
        ))}
      </ol>
      {!closed && caps.ops && (
        <>
          {caps.manage && workers.length > 0 && (
            <Select label={t("maint.assignTo")} value={f.assigned_worker_id} onChange={(e) => setF({ ...f, assigned_worker_id: e.target.value })} placeholder={t("common.none")} options={workers.map((w) => ({ value: w.id, label: w.full_name }))} />
          )}
          <Field label={t("maint.cost")} type="number" step="0.01" min="0" value={f.cost} onChange={(e) => setF({ ...f, cost: e.target.value })} />
          {caps.finance && <Check label={t("maint.recordExpense")} checked={f.record_expense} onChange={(e) => setF({ ...f, record_expense: e.target.checked })} />}
          <TextArea label={t("common.notes")} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} />
          <div className="btn-row">
            {issue.status === "open" && caps.manage && <Button variant="secondary" onClick={() => update("assigned")}>{t("maint.assign")}</Button>}
            {issue.status !== "in_progress" && <Button variant="secondary" onClick={() => update("in_progress")}>{t("maint.startRepair")}</Button>}
            <Button variant="success" onClick={() => update("resolved")}><Icon e="✓" /> {t("maint.markResolved")}</Button>
          </div>
        </>
      )}
      <ErrorBox error={err} />
      <h3>{t("maint.photos")}</h3>
      <Documents entityType="maintenance_issue" entityId={issue.id} canUpload={caps.ops} />
    </div>
  );
}

/* ------------------------------------------------------------------ inventory */

interface Item {
  id: number;
  name: string;
  category: string;
  unit: string;
  quantity_on_hand: string;
  reorder_level: string | null;
  average_unit_cost: string | null;
  low_stock: boolean;
}

export function InventoryPage() {
  const t = useT();
  const label = useEnumLabel();
  const { farm } = useFarm();
  const caps = farmCaps(farm);
  const qc = useQueryClient();
  const { data: meta } = useMeta();
  const { data: items = [], isLoading } = useQuery({ queryKey: ["inventory", farm?.id], queryFn: () => get<Item[]>(`/farms/${farm!.id}/inventory`), enabled: !!farm });
  const { data: suppliers = [] } = useQuery({ queryKey: ["suppliers", farm?.id], queryFn: () => get<{ id: number; name: string; supplies: string | null; phone: string | null }[]>(`/farms/${farm!.id}/suppliers`), enabled: !!farm });
  const [mode, setMode] = useState<null | "item" | "supplier">(null);
  const [mv, setMv] = useState<Item | null>(null);
  const [f, setF] = useState<Record<string, string>>({ category: "feed", unit: "kg" });
  const [m, setM] = useState<Record<string, string | boolean>>({ txn_type: "purchase", record_expense: true });
  const [err, setErr] = useState<unknown>(null);
  const history = useQuery({
    queryKey: ["movements", mv?.id],
    queryFn: () => get<{ id: number; txn_type: string; quantity_delta: string; balance_after: string; unit_cost: string | null; note: string | null; created_at: string }[]>(`/farms/${farm!.id}/inventory/${mv!.id}/movements`),
    enabled: !!mv,
  });
  if (!farm) return <NeedFarm />;
  const refresh = () => qc.invalidateQueries({ predicate: (q) => ["inventory", "movements", "alerts"].includes(String(q.queryKey[0])) });
  const save = async (fn: () => Promise<unknown>, close: () => void) => {
    setErr(null);
    try {
      await fn();
      refresh();
      close();
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <>
      <PageHeader
        title={t("nav.inventory")}
        subtitle={farm.name}
        actions={
          caps.manage && (
            <>
              <Button onClick={() => { setErr(null); setMode("item"); }}><Icon e="➕" /> {t("inventory.addItem")}</Button>
              <Button variant="secondary" onClick={() => { setErr(null); setMode("supplier"); }}><Icon e="➕" /> {t("inventory.addSupplier")}</Button>
            </>
          )
        }
      />
      {isLoading ? (
        <Loading />
      ) : (
        <Card title={t("inventory.stock")}>
          <Table
            rows={items}
            rowKey={(i) => i.id}
            onRowClick={caps.manage ? (i) => { setErr(null); setMv(i); } : undefined}
            empty={<EmptyState icon="📦" title={t("empty.inventory")} />}
            columns={[
              { key: "name", label: t("inventory.item") },
              { key: "category", label: t("task.category"), render: (i) => label(i.category) },
              { key: "qty", label: t("inventory.onHand"), align: "right", render: (i) => <>{fmt.num(i.quantity_on_hand, 2)} {i.unit} {i.low_stock && <StatusBadge s="low_stock" />}</> },
              { key: "reorder_level", label: t("inventory.reorder"), align: "right", render: (i) => (i.reorder_level ? `${fmt.num(i.reorder_level)} ${i.unit}` : "—") },
              { key: "avg", label: t("inventory.avgCost"), align: "right", render: (i) => fmt.money(i.average_unit_cost) },
            ]}
          />
        </Card>
      )}
      <Card title={t("inventory.suppliers")}>
        <Table
          rows={suppliers}
          rowKey={(s) => s.id}
          empty={<p className="muted">{t("empty.suppliers")}</p>}
          columns={[
            { key: "name", label: t("company.name") },
            { key: "supplies", label: t("inventory.supplies"), render: (s) => s.supplies || "—" },
            { key: "phone", label: t("auth.phone"), render: (s) => s.phone || "—" },
          ]}
        />
      </Card>
      <Modal open={mode === "item"} onClose={() => setMode(null)} title={t("inventory.addItem")}>
        <form className="form" onSubmit={(e) => { e.preventDefault(); save(() => post(`/farms/${farm.id}/inventory`, clean({ name: f.name, category: f.category, unit: f.unit, reorder_level: f.reorder_level })), () => setMode(null)); }}>
          <Field label={t("inventory.item")} required value={f.name || ""} onChange={(e) => setF({ ...f, name: e.target.value })} />
          <Select label={t("task.category")} value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} options={(meta?.inventory_categories || ["feed"]).map((c) => ({ value: c, label: label(c) }))} />
          <Select label={t("inventory.unit")} value={f.unit} onChange={(e) => setF({ ...f, unit: e.target.value })} options={(meta?.units || ["kg"]).map((u) => ({ value: u, label: u }))} />
          <Field label={t("inventory.reorder")} type="number" step="0.001" min="0" value={f.reorder_level || ""} onChange={(e) => setF({ ...f, reorder_level: e.target.value })} hint={t("inventory.reorderHint")} />
          <ErrorBox error={err} />
          <Button type="submit" size="lg">{t("common.save")}</Button>
        </form>
      </Modal>
      <Modal open={mode === "supplier"} onClose={() => setMode(null)} title={t("inventory.addSupplier")}>
        <form className="form" onSubmit={(e) => { e.preventDefault(); save(() => post(`/farms/${farm.id}/suppliers`, clean({ name: f.sname, supplies: f.supplies, phone: f.sphone })), () => setMode(null)); }}>
          <Field label={t("company.name")} required value={f.sname || ""} onChange={(e) => setF({ ...f, sname: e.target.value })} />
          <Field label={t("inventory.supplies")} value={f.supplies || ""} onChange={(e) => setF({ ...f, supplies: e.target.value })} placeholder={t("inventory.suppliesEg")} />
          <Field label={t("auth.phone")} type="tel" value={f.sphone || ""} onChange={(e) => setF({ ...f, sphone: e.target.value })} />
          <ErrorBox error={err} />
          <Button type="submit" size="lg">{t("common.save")}</Button>
        </form>
      </Modal>
      <Modal open={!!mv} onClose={() => setMv(null)} title={mv ? `${mv.name} · ${fmt.num(mv.quantity_on_hand, 2)} ${mv.unit}` : ""} wide>
        {mv && (
          <>
            <form
              className="form"
              onSubmit={(e) => {
                e.preventDefault();
                save(() => post(`/farms/${farm.id}/inventory/${mv.id}/movements`, clean({ txn_type: m.txn_type, quantity: m.quantity, unit_cost: m.unit_cost, supplier_id: m.supplier_id ? Number(m.supplier_id) : "", reference: m.reference, note: m.note, record_expense: m.txn_type === "purchase" && caps.finance ? m.record_expense : false })), () => setMv(null));
              }}
            >
              <div className="form-grid">
                <Select label={t("inventory.movement")} value={String(m.txn_type)} onChange={(e) => setM({ ...m, txn_type: e.target.value })} options={["purchase", "consumption", "adjustment", "return", "wastage"].map((x) => ({ value: x, label: label(x) }))} />
                <Field label={t("inventory.quantity")} type="number" step="0.001" required value={String(m.quantity || "")} onChange={(e) => setM({ ...m, quantity: e.target.value })} hint={m.txn_type === "adjustment" ? t("inventory.adjustHint") : undefined} />
                {m.txn_type === "purchase" && <Field label={t("record.unitCost")} type="number" step="0.01" min="0" value={String(m.unit_cost || "")} onChange={(e) => setM({ ...m, unit_cost: e.target.value })} />}
                {m.txn_type === "purchase" && suppliers.length > 0 && <Select label={t("inventory.supplier")} value={String(m.supplier_id || "")} onChange={(e) => setM({ ...m, supplier_id: e.target.value })} placeholder={t("common.none")} options={suppliers.map((s) => ({ value: s.id, label: s.name }))} />}
                <Field label={t("inventory.reference")} value={String(m.reference || "")} onChange={(e) => setM({ ...m, reference: e.target.value })} />
              </div>
              {m.txn_type === "purchase" && caps.finance && <Check label={t("inventory.recordExpense")} checked={!!m.record_expense} onChange={(e) => setM({ ...m, record_expense: e.target.checked })} />}
              <ErrorBox error={err} />
              <Button type="submit" size="lg">{t("common.save")}</Button>
            </form>
            <h3>{t("inventory.history")}</h3>
            <Table
              rows={history.data || []}
              rowKey={(h) => h.id}
              empty={<p className="muted">{t("empty.records")}</p>}
              columns={[
                { key: "created_at", label: t("common.date"), render: (h) => fmt.dateTime(h.created_at) },
                { key: "txn_type", label: t("inventory.movement"), render: (h) => label(h.txn_type) },
                { key: "quantity_delta", label: t("inventory.change"), align: "right", render: (h) => fmt.num(h.quantity_delta, 2) },
                { key: "balance_after", label: t("inventory.balance"), align: "right", render: (h) => fmt.num(h.balance_after, 2) },
              ]}
            />
          </>
        )}
      </Modal>
    </>
  );
}

/* ------------------------------------------------------------------ workers & attendance */

export function WorkersPage() {
  const t = useT();
  const label = useEnumLabel();
  const { farm } = useFarm();
  const qc = useQueryClient();
  const { data: sheds = [] } = useSheds(farm?.id ?? null);
  const [date, setDate] = useState(today());
  const { data: workers = [], isLoading } = useQuery({ queryKey: ["workers", farm?.id], queryFn: () => get<Worker[]>(`/farms/${farm!.id}/workers`), enabled: !!farm });
  const { data: att = [] } = useQuery({
    queryKey: ["attendance", farm?.id, date],
    queryFn: () => get<{ worker_id: number; status: string }[]>(`/farms/${farm!.id}/attendance?work_date=${date}`),
    enabled: !!farm,
  });
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ full_name: "", phone: "", role_title: "", joined_on: "", shed_ids: [] as number[] });
  const [err, setErr] = useState<unknown>(null);
  const mark = useMutation({
    mutationFn: ({ worker_id, status }: { worker_id: number; status: string }) => put(`/farms/${farm!.id}/attendance`, { worker_id, status, work_date: date }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["attendance", farm?.id, date] }),
  });
  if (!farm) return <NeedFarm />;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await post(`/farms/${farm.id}/workers`, clean(f));
      qc.invalidateQueries({ queryKey: ["workers", farm.id] });
      setOpen(false);
      setF({ full_name: "", phone: "", role_title: "", joined_on: "", shed_ids: [] });
    } catch (e) {
      setErr(e);
    }
  };
  const statusOf = (id: number) => att.find((a) => a.worker_id === id)?.status;
  return (
    <>
      <PageHeader title={t("nav.workers")} subtitle={farm.name} actions={<Button size="lg" onClick={() => setOpen(true)}><Icon e="➕" /> {t("worker.add")}</Button>} />
      <Notice>{t("worker.privacy")}</Notice>
      <Card title={t("worker.attendance")} actions={<Field label={t("common.date")} type="date" max={today()} value={date} onChange={(e) => setDate(e.target.value)} />}>
        <ErrorBox error={mark.error} />
        {isLoading ? (
          <Loading />
        ) : !workers.length ? (
          <EmptyState icon="👷" title={t("empty.workers")} body={t("empty.workersBody")} action={<Button onClick={() => setOpen(true)}>{t("worker.add")}</Button>} />
        ) : (
          <ul className="attendance-list">
            {workers
              .filter((w) => w.is_active)
              .map((w) => (
                <li key={w.id}>
                  <div>
                    <strong>{w.full_name}</strong>
                    <small className="muted">
                      {w.role_title || ""} {w.shed_ids.length ? `· ${w.shed_ids.map((id) => sheds.find((s) => s.id === id)?.name).join(", ")}` : ""} {w.user_id ? `· ${t("worker.hasLogin")}` : ""}
                    </small>
                  </div>
                  <div className="seg">
                    {["present", "half_day", "absent", "leave"].map((s) => (
                      <button key={s} className={`seg-btn ${statusOf(w.id) === s ? "selected" : ""}`} aria-pressed={statusOf(w.id) === s} onClick={() => mark.mutate({ worker_id: w.id, status: s })}>
                        {label(s)}
                      </button>
                    ))}
                  </div>
                </li>
              ))}
          </ul>
        )}
      </Card>
      <Modal open={open} onClose={() => setOpen(false)} title={t("worker.add")}>
        <form onSubmit={submit} className="form">
          <Field label={t("auth.fullName")} required value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} />
          <Field label={t("auth.phone")} type="tel" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} />
          <Field label={t("worker.roleTitle")} value={f.role_title} onChange={(e) => setF({ ...f, role_title: e.target.value })} />
          <Field label={t("worker.joined")} type="date" value={f.joined_on} onChange={(e) => setF({ ...f, joined_on: e.target.value })} />
          {sheds.length > 0 && (
            <fieldset className="fieldset">
              <legend>{t("member.sheds")}</legend>
              {sheds.map((s) => (
                <Check key={s.id} label={s.name} checked={f.shed_ids.includes(s.id)} onChange={(e) => setF({ ...f, shed_ids: e.target.checked ? [...f.shed_ids, s.id] : f.shed_ids.filter((x) => x !== s.id) })} />
              ))}
            </fieldset>
          )}
          <p className="muted small">{t("worker.loginHint")}</p>
          <ErrorBox error={err} />
          <Button type="submit" size="lg">{t("common.save")}</Button>
        </form>
      </Modal>
    </>
  );
}

