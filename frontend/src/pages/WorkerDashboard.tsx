/**
 * Farm worker "Today" screen. Phone-first: big tap targets, few words, every string from i18n.
 * All data comes from GET /dashboard/worker, which the server already limits to this worker's sheds and own records
 * (no money, no other workers). Daily entries, check-in/out, task updates and offline issue reports go through the
 * offline queue, so a dropped signal never loses or duplicates a record.
 */
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle, Bell, Bird, Camera, CheckCircle2, Clock, ClipboardList, Droplets, Egg, Filter, HeartPulse, ListChecks, LogIn, LogOut, Mic, Package, Plus, Stethoscope, Wheat, Wrench,
} from "lucide-react";
import { Badge, Button, Card, EmptyState, ErrorBox, Field, LinkButton, Loading, Modal, Notice, PriorityBadge, Select, Stat, TextArea } from "../components/ui";
import { RoleGreeting, RoleMeta } from "../components/RoleBadge";
import { QuickActions, scrollToCard } from "../components/QuickActions";
import { useT } from "../i18n";
import { api, ApiError, get, post } from "../lib/api";
import { useFarm } from "../lib/farm";
import { enqueue, useSyncQueue } from "../lib/offline";

type TaskRow = {
  id: number; title: string; description: string | null; category: string; priority: string; status: string;
  due_date: string | null; shed_id: number | null; overdue: boolean; completion_note: string | null; photo_count: number;
};
type Entry = {
  id: number; shed_id: number; mortality_count: number; feed_kg: string | null; water_litres: string | null;
  eggs_collected: number | null; health_status: "ok" | "sick" | "needs_vet"; note: string | null;
};
type Attendance = { status: string; check_in_at: string | null; check_out_at: string | null; worked_minutes: number };
export interface WorkerDash {
  farm: null | { id: number; name: string; district: string | null; village: string | null; is_layer: boolean };
  farms: { id: number; name: string }[];
  first_name: string;
  date: string;
  server_time?: string;
  sheds: { id: number; name: string }[];
  all_sheds: boolean;
  attendance: Attendance;
  tasks: { done: number; total: number; overdue: number; groups: { shed_id: number | null; shed_name: string | null; tasks: TaskRow[] }[] };
  shed_cards: { shed_id: number; shed_name: string; batch: null | { id: number; code: string; age_days: number; live_birds: number | null; breed: string | null }; entry_today: Entry | null }[];
  alerts: { id: number | string; category: string; priority: string; title: string; message: string; shed_id: number | null; todo: string }[];
  week: { days_present: number; tasks_done: number; entries: number; days: { date: string; attendance: string | null; tasks_done: number }[] };
}

const time = (iso: string | null) => (iso ? new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }) : "");
const num = (v: string | null) => (v == null ? "—" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 }));
const todayIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

export function WorkerHome() {
  const t = useT();
  const { farm } = useFarm();
  const qc = useQueryClient();
  const key = ["worker-dashboard", farm?.id];
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: key,
    queryFn: () => get<WorkerDash>(`/dashboard/worker${farm ? `?farm_id=${farm.id}` : ""}`),
    refetchInterval: 120_000,
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["worker-dashboard"] });
  const [shedFilter, setShedFilter] = useState<string>("all");

  // apply the "Showing:" shed filter to everything below the header (farm-wide items stay visible)
  const view = useMemo<WorkerDash | null>(() => {
    if (!data || shedFilter === "all") return data ?? null;
    const sid = Number(shedFilter);
    const groups = data.tasks.groups.filter((g) => g.shed_id === sid);
    const flat = groups.flatMap((g) => g.tasks);
    return {
      ...data,
      tasks: { ...data.tasks, groups, total: flat.length, done: flat.filter((x) => x.status === "completed" || x.status === "verified").length, overdue: flat.filter((x) => x.overdue).length },
      shed_cards: data.shed_cards.filter((c) => c.shed_id === sid),
      alerts: data.alerts.filter((a) => a.shed_id === null || a.shed_id === sid),
    };
  }, [data, shedFilter]);

  if (isLoading) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={refetch} />;
  if (!data || !data.farm || !view) return <EmptyState icon="👷" title={t("wd.noFarm")} body={t("wd.noFarmBody")} />;
  const fid = data.farm.id;

  return (
    <div className="wd">
      <WorkerHeader d={data} shedFilter={shedFilter} onShedFilter={setShedFilter} />
      <WorkerStats d={view} />
      <QuickActions
        actions={[
          { key: "record", primary: true, icon: ClipboardList, label: t("qa.dailyRecord"), hint: t("qa.dailyRecordHint"), to: "/record" },
          { key: "tasks", icon: ListChecks, label: t("qa.viewTasks"), hint: t("qa.tasksLeft", { n: Math.max(0, view.tasks.total - view.tasks.done) }), onClick: () => scrollToCard("wd-tasks") },
          { key: "report", icon: AlertTriangle, label: t("qa.reportIssue"), hint: t("qa.reportIssueHint"), onClick: () => scrollToCard("wd-report") },
          { key: "sheds", icon: Bird, label: t("qa.mySheds"), hint: t("qa.shedsCount", { n: view.shed_cards.length }), onClick: () => scrollToCard("wd-sheds") },
        ]}
      />
      <div className="dash-grid cols-2 wd-grid">
        <div className="dash-col">
          <div className="o-1"><AttendanceCard farmId={fid} a={data.attendance} onChange={refresh} /></div>
          <div className="o-3" id="wd-sheds"><ShedCards d={view} onChange={refresh} /></div>
          <div className="o-4"><AlertsCard alerts={view.alerts} sheds={data.sheds} /></div>
        </div>
        <div className="dash-col">
          <div className="o-2" id="wd-tasks"><TasksCard farmId={fid} tasks={view.tasks} onChange={refresh} filtered={shedFilter !== "all"} /></div>
          <div className="o-5" id="wd-report"><ReportIssue farmId={fid} sheds={data.sheds} onDone={refresh} /></div>
          <div className="o-6"><WeekCard week={data.week} /></div>
        </div>
      </div>
      <div className="wd-more">
        <LinkButton to="/record?voice=1" variant="secondary"><Mic size={20} strokeWidth={1.75} aria-hidden /> {t("worker.speak")}</LinkButton>
        <LinkButton to="/record" variant="secondary"><Plus size={20} strokeWidth={1.75} aria-hidden /> {t("wd.moreRecords")}</LinkButton>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ summary row */

function WorkerStats({ d }: { d: WorkerDash }) {
  const t = useT();
  const a = d.attendance;
  const entriesDone = d.shed_cards.filter((c) => c.entry_today).length;
  const checkedIn = !!a.check_in_at;
  return (
    <section className="dash-section" aria-label={t("wd.summary")}>
      <div className="stats stats-4">
        <Stat icon={Clock} label={t("wd.stat.attendance")} value={a.check_out_at ? t("wd.stat.out") : checkedIn ? t("wd.stat.in") : t("wd.stat.notIn")} hint={checkedIn ? t("wd.checkedInAt", { time: time(a.check_in_at) }) : t("wd.stat.notInHint")} tone={checkedIn ? "good" : "warn"} />
        <Stat icon={ListChecks} label={t("wd.stat.tasks")} value={`${d.tasks.done}/${d.tasks.total}`} hint={d.tasks.overdue ? t("wd.stat.overdue", { n: d.tasks.overdue }) : t("wd.stat.tasksHint")} tone={d.tasks.overdue ? "bad" : undefined} to="/tasks" />
        <Stat icon={ClipboardList} label={t("wd.stat.entries")} value={`${entriesDone}/${d.shed_cards.length}`} hint={t("wd.stat.entriesHint")} tone={d.shed_cards.length && entriesDone < d.shed_cards.length ? "warn" : undefined} />
        <Stat icon={Bell} label={t("wd.stat.alerts")} value={String(d.alerts.length)} hint={t("wd.stat.alertsHint")} tone={d.alerts.length ? "bad" : undefined} />
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ 1. header */

function WorkerHeader({ d, shedFilter, onShedFilter }: { d: WorkerDash; shedFilter: string; onShedFilter: (v: string) => void }) {
  const t = useT();
  const date = new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" });
  const assigned = d.all_sheds ? t("wd.assignedAll") : t("wd.assigned", { sheds: d.sheds.map((s) => s.name).join(", ") || "—" });
  return (
    <header className="wd-head">
      <div>
        <RoleGreeting name={d.first_name} />
        <p className="greet-date">{date}</p>
        <RoleMeta extra={assigned} />
      </div>
      {d.sheds.length > 1 && (
        <div className="shed-filter">
          <div className="shed-filter-row" title={t("wd.filterHelp")}>
            <Filter size={16} strokeWidth={1.75} aria-hidden />
            <label htmlFor="wd-shed-filter">{t("wd.showing")}</label>
            <select id="wd-shed-filter" value={shedFilter} onChange={(e) => onShedFilter(e.target.value)} aria-describedby="wd-shed-filter-help">
              <option value="all">{d.all_sheds ? t("wd.allSheds") : t("wd.allMySheds")}</option>
              {d.sheds.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </div>
          <small id="wd-shed-filter-help" className="shed-filter-help">{t("wd.filterHelp")}</small>
        </div>
      )}
    </header>
  );
}

/* ------------------------------------------------------------------ 2. attendance */

function useMinuteTick() {
  const [, setN] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setN((n) => n + 1), 60_000);
    return () => clearInterval(id);
  }, []);
}

function AttendanceCard({ farmId, a, onChange }: { farmId: number; a: Attendance; onChange: () => void }) {
  const t = useT();
  useMinuteTick();
  const queue = useSyncQueue();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const pending = queue.find((q) => q.farm_id === farmId && (q.op_type === "check_in" || q.op_type === "check_out") && q.status === "pending");
  const inAt = a.check_in_at || (pending?.op_type === "check_in" ? pending.created_at : null);
  const outAt = a.check_out_at || (pending?.op_type === "check_out" ? pending.created_at : null);
  const minutes = inAt ? Math.max(0, Math.floor(((outAt ? new Date(outAt) : new Date()).getTime() - new Date(inAt).getTime()) / 60000)) : 0;
  const worked = t("wd.duration", { h: Math.floor(minutes / 60), m: minutes % 60 });

  const tap = async (op: "check_in" | "check_out") => {
    setBusy(true);
    setErr(null);
    const r = await enqueue({ op_type: op, farm_id: farmId, payload: {}, label: t(op === "check_in" ? "wd.checkIn" : "wd.checkOut") });
    setBusy(false);
    if (r.status === "failed") setErr(r.error || t("wd.failed"));
    onChange();
  };

  return (
    <Card className="wd-card wd-attend" title={t("wd.attendance")} subtitle={t("wd.attendanceSub")}>
      {!inAt ? (
        <div className="wd-attend-row">
          <div className="wd-attend-status">
            <span className="dot" aria-hidden />
            <div><strong>{t("wd.notCheckedIn")}</strong><small>{t("wd.notCheckedInHint")}</small></div>
          </div>
          <Button onClick={() => tap("check_in")} loading={busy}>
            <LogIn size={18} strokeWidth={1.75} aria-hidden /> {t("wd.checkIn")}
          </Button>
        </div>
      ) : !outAt ? (
        <div className="wd-attend-row">
          <div className="wd-attend-status is-in">
            <span className="dot" aria-hidden />
            <div><strong>{t("wd.checkedInAt", { time: time(inAt) })}</strong><small>{t("wd.workedSoFar", { worked })}</small></div>
          </div>
          <Button variant="secondary" onClick={() => tap("check_out")} loading={busy}>
            <LogOut size={18} strokeWidth={1.75} aria-hidden /> {t("wd.checkOut")}
          </Button>
        </div>
      ) : (
        <p className="wd-attend-done">
          <CheckCircle2 size={22} strokeWidth={1.75} aria-hidden />
          <span>{t("wd.dayDone", { worked })}<br /><small>{time(inAt)} – {time(outAt)}</small></span>
        </p>
      )}
      {pending && <p className="wd-pending">{t("wd.pendingSync")}</p>}
      {err && <Notice tone="warn">{err}</Notice>}
    </Card>
  );
}

/* ------------------------------------------------------------------ 3. today's tasks */

function TasksCard({ farmId, tasks, onChange, filtered = false }: { farmId: number; tasks: WorkerDash["tasks"]; onChange: () => void; filtered?: boolean }) {
  const t = useT();
  const queue = useSyncQueue();
  const [noteFor, setNoteFor] = useState<TaskRow | null>(null);
  const queuedDone = useMemo(
    () => new Set(queue.filter((q) => q.op_type === "task_status" && q.status === "pending" && q.payload.status === "completed").map((q) => Number(q.payload.task_id))),
    [queue],
  );
  const doneCount = tasks.done + tasks.groups.flatMap((g) => g.tasks).filter((x) => queuedDone.has(x.id) && x.status !== "completed" && x.status !== "verified").length;
  const pct = tasks.total ? Math.round((doneCount * 100) / tasks.total) : 0;

  const done = async (task: TaskRow, note?: string) => {
    const r = await enqueue({ op_type: "task_status", farm_id: farmId, payload: { task_id: task.id, status: "completed", ...(note ? { note } : {}) }, label: `${task.title} → ${t("task.done")}` });
    onChange();
    return r;
  };

  return (
    <Card className="wd-card" title={t("worker.tasks")} subtitle={t("wd.tasksSub")}>
      {tasks.total === 0 ? (
        <EmptyState icon="✅" title={filtered ? t("wd.noTasksShed") : t("wd.noTasksToday")} body={t("wd.noTasksTodayBody")} />
      ) : (
        <>
          <div className="wd-progress" role="progressbar" aria-valuemin={0} aria-valuemax={tasks.total} aria-valuenow={doneCount} aria-label={t("wd.tasksProgress", { done: doneCount, total: tasks.total })}>
            <div className="wd-progress-bar"><span style={{ width: `${pct}%` }} /></div>
            <strong>{t("wd.tasksProgress", { done: doneCount, total: tasks.total })}</strong>
          </div>
          {tasks.groups.map((g) => (
            <section key={g.shed_id ?? "none"} className="wd-task-group">
              <h3>{g.shed_name || t("wd.generalTasks")}</h3>
              <ul className="wd-tasks">
                {g.tasks.map((task) => {
                  const isDone = task.status === "completed" || task.status === "verified" || queuedDone.has(task.id);
                  return (
                    <li key={task.id} className={`wd-task ${isDone ? "is-done" : ""} ${task.overdue ? "is-overdue" : ""}`}>
                      <div className="wd-task-text">
                        <strong>{task.title}</strong>
                        {task.overdue && <Badge tone="bad">{t("wd.overdue")}</Badge>}
                        {task.description && <p className="muted small">{task.description}</p>}
                        {task.completion_note && <p className="muted small">“{task.completion_note}”</p>}
                      </div>
                      {isDone ? (
                        <span className="wd-done-mark"><CheckCircle2 size={26} strokeWidth={1.75} aria-hidden /> <span className="sr-only">{t("task.done")}</span></span>
                      ) : (
                        <div className="wd-task-actions">
                          <Button variant="success" onClick={() => done(task)} aria-label={`${t("task.done")}: ${task.title}`} title={t("wd.markDoneTip")}>
                            <CheckCircle2 size={18} strokeWidth={1.75} aria-hidden /> {t("task.done")}
                          </Button>
                          <Button variant="ghost" onClick={() => setNoteFor(task)} aria-label={t("wd.doneWithNote")} title={t("wd.doneWithNote")}>
                            <Camera size={18} strokeWidth={1.75} aria-hidden /> <span className="btn-text-md">{t("wd.addNote")}</span>
                          </Button>
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </>
      )}
      <TaskNoteModal task={noteFor} onClose={() => setNoteFor(null)} onDone={done} />
    </Card>
  );
}

async function uploadPhoto(file: File, entityType: string, entityId: number) {
  const form = new FormData();
  form.append("file", file);
  form.append("entity_type", entityType);
  form.append("entity_id", String(entityId));
  form.append("kind", "photo");
  await api("/documents", { method: "POST", form });
}

function TaskNoteModal({ task, onClose, onDone }: { task: TaskRow | null; onClose: () => void; onDone: (t: TaskRow, note?: string) => Promise<{ status: string; error?: string }> }) {
  const t = useT();
  const [note, setNote] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setNote("");
    setFile(null);
    setErr(null);
  }, [task]);
  if (!task) return null;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      if (file) {
        if (!navigator.onLine) throw new Error(t("wd.photoNeedsNet"));
        await uploadPhoto(file, "task", task.id);
      }
      const r = await onDone(task, note.trim() || undefined);
      if (r.status === "failed") throw new Error(r.error || t("wd.failed"));
      onClose();
    } catch (e2) {
      setErr((e2 as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open title={task.title} onClose={onClose}>
      <form onSubmit={submit} className="wd-form">
        <TextArea label={t("wd.noteOptional")} value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={2000} />
        <PhotoPicker file={file} onChange={setFile} />
        {err && <Notice tone="warn">{err}</Notice>}
        <Button type="submit" size="xl" variant="success" loading={busy}><CheckCircle2 size={22} strokeWidth={1.75} aria-hidden /> {t("wd.markDone")}</Button>
      </form>
    </Modal>
  );
}

function PhotoPicker({ file, onChange }: { file: File | null; onChange: (f: File | null) => void }) {
  const t = useT();
  return (
    <label className="wd-photo">
      <Camera size={22} strokeWidth={1.75} aria-hidden />
      <span>{file ? file.name : t("wd.addPhoto")}</span>
      <input type="file" accept="image/*" capture="environment" className="sr-only" onChange={(e) => onChange(e.target.files?.[0] || null)} />
    </label>
  );
}

/* ------------------------------------------------------------------ 4 + 6. shed cards and the daily entry */

function ShedCards({ d, onChange }: { d: WorkerDash; onChange: () => void }) {
  const t = useT();
  const queue = useSyncQueue();
  const [entryFor, setEntryFor] = useState<WorkerDash["shed_cards"][number] | null>(null);
  const today = todayIso();
  const queuedShed = (shedId: number) =>
    queue.find((q) => q.op_type === "daily_entry" && q.farm_id === d.farm!.id && q.status !== "failed" && Number(q.payload.shed_id) === shedId && (q.payload.entry_date || today) === today);
  if (!d.shed_cards.length) return <Card className="wd-card" title={t("wd.mySheds")} subtitle={t("wd.myShedsSub")}><EmptyState icon="🏚️" title={t("wd.noSheds")} body={t("wd.noShedsBody")} /></Card>;
  return (
    <Card className="wd-card" title={t("wd.mySheds")} subtitle={t("wd.myShedsSub")}>
      <ul className="wd-shed-cards">
        {d.shed_cards.map((c) => {
          const q = queuedShed(c.shed_id);
          const status = c.entry_today ? "done" : q ? "pending_sync" : "pending";
          return (
            <li key={c.shed_id} className={`wd-shed status-${status}`}>
              <div className="wd-shed-top">
                <h3>{c.shed_name}</h3>
                {status === "done" ? <Badge tone="good">{t("wd.entryDone")}</Badge> : status === "pending_sync" ? <Badge tone="info">{t("wd.entrySaved")}</Badge> : <Badge tone="warn">{t("wd.entryPending")}</Badge>}
              </div>
              {c.batch ? (
                <div className="wd-shed-facts">
                  <span><Bird size={18} strokeWidth={1.75} aria-hidden /> {c.batch.live_birds != null ? t("wd.birds", { n: c.batch.live_birds.toLocaleString("en-IN") }) : "—"}</span>
                  <span title={t("wd.ageTip")}>{t("wd.day", { n: c.batch.age_days })}</span>
                  <span className="muted" title={t("wd.batchCodeTip")}>{c.batch.code}</span>
                </div>
              ) : (
                <p className="muted small">{t("wd.noBatch")}</p>
              )}
              {c.entry_today ? (
                <p className="muted small">{t("wd.entrySummary", { dead: c.entry_today.mortality_count, feed: num(c.entry_today.feed_kg), water: num(c.entry_today.water_litres) })}</p>
              ) : !q ? (
                <Button onClick={() => setEntryFor(c)}><Plus size={18} strokeWidth={1.75} aria-hidden /> {t("wd.addEntry")}</Button>
              ) : null}
            </li>
          );
        })}
      </ul>
      <DailyEntryModal card={entryFor} farmId={d.farm!.id} isLayer={d.farm!.is_layer} onClose={() => setEntryFor(null)} onSaved={onChange} />
    </Card>
  );
}

const MORTALITY_TAPS = [0, 1, 2, 5, 10, 20];

function DailyEntryModal({ card, farmId, isLayer, onClose, onSaved }: { card: WorkerDash["shed_cards"][number] | null; farmId: number; isLayer: boolean; onClose: () => void; onSaved: () => void }) {
  const t = useT();
  const [dead, setDead] = useState<string>("0");
  const [feed, setFeed] = useState("");
  const [water, setWater] = useState("");
  const [eggs, setEggs] = useState("");
  const [health, setHealth] = useState<"ok" | "sick" | "needs_vet">("ok");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [fieldErr, setFieldErr] = useState<Record<string, string>>({});
  useEffect(() => {
    setDead("0"); setFeed(""); setWater(""); setEggs(""); setHealth("ok"); setNote(""); setErr(null); setFieldErr({});
  }, [card]);
  if (!card) return null;
  const live = card.batch?.live_birds ?? null;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const fe: Record<string, string> = {};
    const n = Number(dead || 0);
    if (!Number.isInteger(n) || n < 0) fe.dead = t("wd.errWhole");
    else if (n > 0 && !card.batch) fe.dead = t("wd.errNoBatch");
    else if (live != null && n > live) fe.dead = t("wd.errTooMany", { n: live });
    for (const [k, v] of [["feed", feed], ["water", water]] as const) if (v && !(Number(v) >= 0)) fe[k] = t("wd.errNumber");
    if (eggs && !(Number.isInteger(Number(eggs)) && Number(eggs) >= 0)) fe.eggs = t("wd.errWhole");
    setFieldErr(fe);
    if (Object.keys(fe).length) return;
    setBusy(true);
    setErr(null);
    const payload: Record<string, unknown> = { shed_id: card.shed_id, entry_date: todayIso(), mortality_count: n, health_status: health };
    if (feed) payload.feed_kg = feed;
    if (water) payload.water_litres = water;
    if (isLayer && eggs) payload.eggs_collected = Number(eggs);
    if (note.trim()) payload.note = note.trim();
    const r = await enqueue({ op_type: "daily_entry", farm_id: farmId, payload, label: `${t("wd.dailyEntry")} · ${card.shed_name}` });
    setBusy(false);
    if (r.status === "failed") {
      setErr(r.error || t("wd.failed"));
      return;
    }
    onSaved();
    onClose();
  };

  return (
    <Modal open title={`${t("wd.dailyEntry")} · ${card.shed_name}`} onClose={onClose}>
      <form onSubmit={submit} className="wd-form wd-entry" noValidate>
        {card.batch && <p className="muted small">{card.batch.code} · {t("wd.day", { n: card.batch.age_days })}</p>}
        <fieldset className="wd-fieldset">
          <legend><HeartPulse size={18} strokeWidth={1.75} aria-hidden /> {t("wd.deadToday")}</legend>
          <div className="chip-row" role="group" aria-label={t("wd.deadToday")}>
            {MORTALITY_TAPS.map((v) => (
              <button type="button" key={v} className={`chip wd-chip ${dead === String(v) ? "selected" : ""}`} aria-pressed={dead === String(v)} onClick={() => setDead(String(v))}>{v}</button>
            ))}
          </div>
          <Field label={t("wd.otherNumber")} type="number" inputMode="numeric" min={0} step={1} value={dead} onChange={(e) => setDead(e.target.value)} error={fieldErr.dead} />
        </fieldset>
        <div className="wd-two">
          <Field label={<><Wheat size={16} strokeWidth={1.75} aria-hidden /> {t("wd.feedKg")}</>} type="number" inputMode="decimal" min={0} step="0.1" value={feed} onChange={(e) => setFeed(e.target.value)} error={fieldErr.feed} />
          <Field label={<><Droplets size={16} strokeWidth={1.75} aria-hidden /> {t("wd.waterL")}</>} type="number" inputMode="decimal" min={0} step="1" value={water} onChange={(e) => setWater(e.target.value)} error={fieldErr.water} />
        </div>
        {isLayer && (
          <Field label={<><Egg size={16} strokeWidth={1.75} aria-hidden /> {t("wd.eggs")}</>} type="number" inputMode="numeric" min={0} step={1} value={eggs} onChange={(e) => setEggs(e.target.value)} error={fieldErr.eggs} />
        )}
        <fieldset className="wd-fieldset">
          <legend><Stethoscope size={18} strokeWidth={1.75} aria-hidden /> {t("wd.health")}</legend>
          <div className="wd-health" role="radiogroup" aria-label={t("wd.health")}>
            {(["ok", "sick", "needs_vet"] as const).map((h) => (
              <button type="button" role="radio" aria-checked={health === h} key={h} className={`wd-health-btn h-${h} ${health === h ? "selected" : ""}`} onClick={() => setHealth(h)}>
                {t(`wd.health.${h}`)}
              </button>
            ))}
          </div>
        </fieldset>
        {(health !== "ok" || note) && <TextArea label={t("wd.whatSeen")} value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={2000} />}
        {err && <Notice tone="warn">{err}</Notice>}
        <Button type="submit" size="xl" loading={busy}><CheckCircle2 size={22} strokeWidth={1.75} aria-hidden /> {t("wd.saveEntry")}</Button>
        <p className="muted small">{t("wd.offlineHint")}</p>
      </form>
    </Modal>
  );
}

/* ------------------------------------------------------------------ 5. alerts */

function AlertsCard({ alerts, sheds }: { alerts: WorkerDash["alerts"]; sheds: WorkerDash["sheds"] }) {
  const t = useT();
  const shedName = (id: number | null) => sheds.find((s) => s.id === id)?.name;
  return (
    <Card className="wd-card" title={t("wd.alerts")} subtitle={t("wd.alertsSub")}>
      {alerts.length === 0 ? (
        <EmptyState icon="✅" title={t("wd.noAlerts")} body={t("wd.noAlertsBody")} />
      ) : (
        <ul className="wd-alerts">
          {alerts.map((a) => (
            <li key={a.id} className={`wd-alert p-${a.priority}`}>
              <div className="wd-alert-top">
                <AlertTriangle size={20} strokeWidth={1.75} aria-hidden />
                <strong>{a.title}</strong>
                <PriorityBadge p={a.priority} />
              </div>
              {a.message && <p className="small">{a.message}{shedName(a.shed_id) && !a.title.includes(shedName(a.shed_id)!) ? ` · ${shedName(a.shed_id)}` : ""}</p>}
              <p className="wd-todo"><strong>{t("wd.whatToDo")}</strong> {t(`wd.todo.${a.todo}`)}</p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------ 7. report issue */

const ISSUE_KINDS = [
  { kind: "equipment", icon: Wrench },
  { kind: "disease", icon: Stethoscope },
  { kind: "feed_shortage", icon: Package },
  { kind: "other", icon: AlertTriangle },
] as const;

function ReportIssue({ farmId, sheds, onDone }: { farmId: number; sheds: WorkerDash["sheds"]; onDone: () => void }) {
  const t = useT();
  const [kind, setKind] = useState<(typeof ISSUE_KINDS)[number]["kind"] | null>(null);
  const [shedId, setShedId] = useState<string>("");
  const [note, setNote] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  const open = (k: (typeof ISSUE_KINDS)[number]["kind"]) => {
    setKind(k); setShedId(sheds.length === 1 ? String(sheds[0].id) : ""); setNote(""); setFile(null); setErr(null);
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!kind) return;
    if (kind === "disease" && !shedId) {
      setErr(t("wd.pickShed"));
      return;
    }
    setBusy(true);
    setErr(null);
    const payload: Record<string, unknown> = { kind, ...(shedId ? { shed_id: Number(shedId) } : {}), ...(note.trim() ? { note: note.trim() } : {}) };
    try {
      if (navigator.onLine) {
        const r = await post<{ record_type: string; record_id: number; title: string }>(`/farms/${farmId}/issues/report`, payload);
        if (file && (r.record_type === "maintenance_issue" || r.record_type === "health_record")) await uploadPhoto(file, r.record_type, r.record_id);
        setSent(t("wd.reportSent"));
      } else {
        await enqueue({ op_type: "issue_report", farm_id: farmId, payload, label: t(`wd.issue.${kind}`) });
        setSent(t("wd.reportQueued"));
      }
      setKind(null);
      onDone();
    } catch (e2) {
      setErr(e2 instanceof ApiError ? e2.message : (e2 as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card className="wd-card" title={t("wd.report")} subtitle={t("wd.reportSub")}>
      <div className="wd-issue-grid">
        {ISSUE_KINDS.map(({ kind: k, icon: I }) => (
          <button key={k} type="button" className={`wd-issue-btn k-${k}`} onClick={() => open(k)}>
            <I size={26} strokeWidth={1.75} aria-hidden />
            <span>{t(`wd.issue.${k}`)}</span>
          </button>
        ))}
      </div>
      {sent && <Notice tone="success">{sent}</Notice>}
      <Modal open={!!kind} title={kind ? t(`wd.issue.${kind}`) : ""} onClose={() => setKind(null)}>
        <form onSubmit={submit} className="wd-form">
          {sheds.length > 1 && (
            <Select label={t("wd.whichShed")} value={shedId} onChange={(e) => setShedId(e.target.value)} placeholder={t("wd.chooseShed")} options={sheds.map((s) => ({ value: s.id, label: s.name }))} />
          )}
          <TextArea label={t("wd.noteOptional")} value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={2000} />
          {(kind === "equipment" || kind === "disease" || kind === "other") && <PhotoPicker file={file} onChange={setFile} />}
          {err && <Notice tone="warn">{err}</Notice>}
          <Button type="submit" size="xl" loading={busy}>{t("wd.sendReport")}</Button>
          <p className="muted small">{t("wd.reportWho")}</p>
        </form>
      </Modal>
    </Card>
  );
}

/* ------------------------------------------------------------------ 8. my week */

function WeekCard({ week }: { week: WorkerDash["week"] }) {
  const t = useT();
  return (
    <Card className="wd-card" title={t("wd.myWeek")} subtitle={t("wd.myWeekSub")}>
      <div className="wd-week-stats">
        <div><strong>{week.days_present}</strong><span>{t("wd.daysPresent")}</span></div>
        <div><strong>{week.tasks_done}</strong><span>{t("wd.tasksDone")}</span></div>
        <div><strong>{week.entries}</strong><span>{t("wd.entries")}</span></div>
      </div>
      <ol className="wd-week-days" aria-label={t("wd.myWeek")}>
        {week.days.map((d) => {
          const day = new Date(`${d.date}T00:00:00`);
          const present = d.attendance === "present" || d.attendance === "half_day";
          return (
            <li key={d.date} className={present ? "present" : ""} title={`${day.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "short" })}: ${present ? t("wd.present") : t("wd.notPresent")} · ${t("wd.tasksDoneN", { n: d.tasks_done })}`}>
              <span className="wd-dot" aria-hidden />
              <span className="wd-day-l">{day.toLocaleDateString("en-IN", { weekday: "narrow" })}</span>
              <span className="sr-only">{present ? t("wd.present") : t("wd.notPresent")}, {t("wd.tasksDoneN", { n: d.tasks_done })}</span>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}
