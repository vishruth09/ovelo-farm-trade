import { useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, EmptyState, ErrorBox, Field, Loading, Modal, PageHeader, PriorityBadge, Select, Stat, StatusBadge, Table, Tabs, TextArea } from "../components/ui";
import { Icon } from "../components/Icon";
import { useEnumLabel, useT } from "../i18n";
import { get, post, put, qs } from "../lib/api";
import { fmt } from "../lib/format";
import { AdminVets } from "../components/AdminVets";
import { AdminBuyers } from "../components/AdminBuyers";
import { LogInAsButton, TestTheAppCard } from "../components/AdminSwitch";

type Tab = "overview" | "users" | "farms" | "listings" | "verifications" | "vets" | "buyers" | "disputes" | "reviews" | "payments" | "transactions" | "anomalies" | "audit" | "settings";
type Row = Record<string, unknown>;
const s = (v: unknown) => (v === null || v === undefined || v === "" ? "—" : String(v));

export function AdminPage() {
  const t = useT();
  const [tab, setTab] = useState<Tab>(() => (new URLSearchParams(window.location.search).get("tab") as Tab) || "overview");
  const tabs: Tab[] = ["overview", "users", "farms", "listings", "verifications", "vets", "buyers", "disputes", "reviews", "payments", "transactions", "anomalies", "audit", "settings"];
  return (
    <>
      <PageHeader title={t("nav.admin")} subtitle={t("admin.subtitle")} />
      <Tabs value={tab} onChange={setTab} tabs={tabs.map((x) => ({ id: x, label: t(`admin.tab.${x}`) }))} />
      {tab === "overview" && <Overview go={setTab} />}
      {tab === "users" && <Users />}
      {tab === "farms" && <SimpleList path="/admin/farms" cols={["name", "owner", "district", "state", "poultry_type", "farm_type", "status", "active_batches"]} empty="empty.farms" />}
      {tab === "listings" && <Listings />}
      {tab === "verifications" && <Verifications />}
      {tab === "vets" && <AdminVets />}
      {tab === "buyers" && <AdminBuyers />}
      {tab === "disputes" && <Disputes />}
      {tab === "reviews" && <Reviews />}
      {tab === "payments" && <SimpleList path="/admin/payments" cols={["id", "order_id", "provider", "provider_reference", "status", "amount", "created_at"]} empty="empty.payments" />}
      {tab === "transactions" && <SimpleList path="/admin/transactions" cols={["transaction_ref", "order_id", "buyer_id", "seller_id", "product_name", "quantity", "line_total", "payment_status", "completed_at"]} empty="empty.transactions" />}
      {tab === "anomalies" && <Anomalies />}
      {tab === "audit" && <Audit />}
      {tab === "settings" && <Settings />}
    </>
  );
}

function Overview({ go }: { go: (t: Tab) => void }) {
  const t = useT();
  const { data, isLoading, error } = useQuery({ queryKey: ["admin-overview"], queryFn: () => get<Record<string, number | string>>("/admin/overview") });
  if (isLoading) return <Loading />;
  if (error || !data) return <ErrorBox error={error} />;
  const items: [string, Tab][] = [
    ["users", "users"], ["active_users", "users"], ["farms", "farms"], ["active_batches", "farms"], ["active_listings", "listings"], ["orders_open", "transactions"],
    ["orders_completed", "transactions"], ["pending_verifications", "verifications"], ["open_disputes", "disputes"], ["flagged_reviews", "reviews"], ["anomaly_signals", "anomalies"],
  ];
  return (
    <>
      <div className="stats">
        {items.map(([k, tab]) => (
          <button key={k} className="stat stat-link" onClick={() => go(tab)}>
            <span className="stat-label">{t(`admin.ov.${k}`)}</span>
            <span className={`stat-value ${["pending_verifications", "open_disputes", "flagged_reviews", "anomaly_signals"].includes(k) && Number(data[k]) > 0 ? "tone-warn" : ""}`}>{fmt.int(data[k])}</span>
          </button>
        ))}
        <Stat label={t("admin.ov.ledger_value")} value={fmt.money0(data.ledger_value)} />
      </div>
      <TestTheAppCard />
    </>
  );
}

function SimpleList({ path, cols, empty }: { path: string; cols: string[]; empty: string }) {
  const t = useT();
  const label = useEnumLabel();
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", path], queryFn: () => get<Row[] | { items: Row[] }>(path) });
  if (isLoading) return <Loading />;
  const rows = Array.isArray(data) ? data : data?.items || [];
  return (
    <>
      <ErrorBox error={error} />
      <Table
        rows={rows}
        rowKey={(r) => String(r.id ?? r.transaction_ref ?? JSON.stringify(r))}
        empty={<EmptyState icon="📭" title={t(empty)} />}
        columns={cols.map((c) => ({
          key: c,
          label: label(c),
          render: (r: Row) => (c === "status" || c.endsWith("_status") ? <StatusBadge s={s(r[c])} /> : c.endsWith("_at") ? fmt.dateTime(r[c] as string) : s(r[c])),
        }))}
      />
    </>
  );
}

function Users() {
  const t = useT();
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [sel, setSel] = useState<Row | null>(null);
  const [role, setRole] = useState("buyer");
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const { data, isLoading } = useQuery({ queryKey: ["admin-users", search], queryFn: () => get<{ total: number; items: Row[] }>(`/admin/users${qs({ q: search })}`) });
  const act = async (fn: () => Promise<unknown>) => {
    setErr(null);
    try {
      await fn();
      qc.invalidateQueries({ queryKey: ["admin-users"] });
      setSel(null);
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <>
      <form className="search-bar" onSubmit={(e) => { e.preventDefault(); setSearch(q); }}>
        <Field label={t("admin.searchUsers")} value={q} onChange={(e) => setQ(e.target.value)} />
        <Button type="submit"><Icon e="🔍" /></Button>
      </form>
      {isLoading ? (
        <Loading />
      ) : (
        <Table
          rows={data?.items || []}
          rowKey={(r) => r.id as number}
          onRowClick={setSel}
          empty={<EmptyState icon="👤" title={t("empty.users")} />}
          columns={[
            { key: "full_name", label: t("auth.fullName"), render: (r) => s(r.full_name) },
            { key: "contact", label: t("member.contact"), render: (r) => s(r.email || r.phone) },
            { key: "roles", label: t("profile.roles"), render: (r) => (r.roles as string[]).map((x) => t(`role.${x}`)).join(", ") },
            { key: "is_active", label: t("common.status"), render: (r) => <StatusBadge s={r.is_active ? "active" : "inactive"} /> },
            { key: "created_at", label: t("common.date"), render: (r) => fmt.date(r.created_at as string) },
            { key: "login_as", label: "", render: (r) => <LogInAsButton userId={r.id as number} name={s(r.full_name)} roles={r.roles as string[]} /> },
          ]}
        />
      )}
      <Modal open={!!sel} onClose={() => setSel(null)} title={s(sel?.full_name)}>
        {sel && (
          <div className="form">
            <ErrorBox error={err} />
            <div className="inline-form">
              <Select label={t("member.role")} value={role} onChange={(e) => setRole(e.target.value)} options={["farm_owner", "farm_manager", "worker", "veterinarian", "buyer", "seller", "admin"].map((r) => ({ value: r, label: t(`role.${r}`) }))} />
              <Button onClick={() => act(() => post(`/admin/users/${sel.id}/roles`, { role, action: "grant" }))}>{t("admin.grant")}</Button>
              <Button variant="ghost" onClick={() => act(() => post(`/admin/users/${sel.id}/roles`, { role, action: "revoke" }))}>{t("admin.revoke")}</Button>
            </div>
            <TextArea label={t("orders.reason")} value={reason} onChange={(e) => setReason(e.target.value)} />
            <Button variant={sel.is_active ? "danger" : "primary"} disabled={reason.length < 3} onClick={() => act(() => post(`/admin/users/${sel.id}/active`, { is_active: !sel.is_active, reason }))}>
              {sel.is_active ? t("admin.suspend") : t("admin.reactivate")}
            </Button>
          </div>
        )}
      </Modal>
    </>
  );
}

function Decide<T extends Row>({ row, title, onClose, children }: { row: T | null; title: string; onClose: () => void; children: (r: T) => ReactNode }) {
  return (
    <Modal open={!!row} onClose={onClose} title={title}>
      {row && children(row)}
    </Modal>
  );
}

function Listings() {
  const t = useT();
  const qc = useQueryClient();
  const [status, setStatus] = useState("active");
  const [sel, setSel] = useState<Row | null>(null);
  const [note, setNote] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const { data = [], isLoading } = useQuery({ queryKey: ["admin-listings", status], queryFn: () => get<Row[]>(`/admin/listings?status=${status}`) });
  const act = async (action: "remove" | "restore") => {
    setErr(null);
    try {
      await post(`/admin/listings/${sel!.id}/moderate`, { action, note });
      qc.invalidateQueries({ queryKey: ["admin-listings"] });
      setSel(null);
      setNote("");
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <>
      <Select label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)} options={["active", "removed", "paused", "sold_out", "draft"].map((x) => ({ value: x, label: t(`enum.${x}`) }))} />
      {isLoading ? <Loading /> : (
        <Table
          rows={data}
          rowKey={(r) => r.id as number}
          onRowClick={setSel}
          empty={<EmptyState icon="🏷️" title={t("empty.listings")} />}
          columns={[
            { key: "title", label: t("market.product"), render: (r) => s(r.title) },
            { key: "seller", label: t("orders.seller"), render: (r) => s(r.seller_name ?? r.seller_id) },
            { key: "price", label: t("market.price"), align: "right", render: (r) => fmt.money(r.price_per_unit as string) },
            { key: "status", label: t("common.status"), render: (r) => <StatusBadge s={s(r.status)} /> },
          ]}
        />
      )}
      <Decide row={sel} title={s(sel?.title)} onClose={() => setSel(null)}>
        {(r) => (
          <div className="form">
            <TextArea label={t("admin.note")} required value={note} onChange={(e) => setNote(e.target.value)} />
            <ErrorBox error={err} />
            {r.status === "removed" ? <Button disabled={note.length < 3} onClick={() => act("restore")}>{t("admin.restore")}</Button> : <Button variant="danger" disabled={note.length < 3} onClick={() => act("remove")}>{t("admin.remove")}</Button>}
          </div>
        )}
      </Decide>
    </>
  );
}

function Verifications() {
  const t = useT();
  const qc = useQueryClient();
  const [status, setStatus] = useState("pending");
  const [sel, setSel] = useState<Row | null>(null);
  const [note, setNote] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const { data = [], isLoading } = useQuery({ queryKey: ["admin-verifications", status], queryFn: () => get<Row[]>(`/admin/verifications?status=${status}`) });
  const decide = async (decision: "approved" | "rejected" | "revoked") => {
    setErr(null);
    try {
      await post(`/admin/verifications/${sel!.id}/decide`, { decision, note });
      qc.invalidateQueries({ queryKey: ["admin-verifications"] });
      setSel(null);
      setNote("");
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <>
      <Select label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)} options={["pending", "approved", "rejected", "revoked"].map((x) => ({ value: x, label: t(`enum.${x}`) }))} />
      <p className="muted small">{t("admin.verifyHint")}</p>
      {isLoading ? <Loading /> : (
        <Table
          rows={data}
          rowKey={(r) => r.id as number}
          onRowClick={setSel}
          empty={<EmptyState icon="🪪" title={t("empty.verificationsAdmin")} />}
          columns={[
            { key: "user_name", label: t("auth.fullName"), render: (r) => s(r.user_name) },
            { key: "verification_type", label: t("profile.verificationType"), render: (r) => t(`verif.${r.verification_type}`) },
            { key: "submitted_note", label: t("common.notes"), render: (r) => s(r.submitted_note) },
            { key: "status", label: t("common.status"), render: (r) => <StatusBadge s={s(r.status)} /> },
            { key: "created_at", label: t("common.date"), render: (r) => fmt.date(r.created_at as string) },
          ]}
        />
      )}
      <Decide row={sel} title={`${s(sel?.user_name)} · ${sel ? t(`verif.${sel.verification_type}`) : ""}`} onClose={() => setSel(null)}>
        {(r) => (
          <div className="form">
            <TextArea label={t("admin.note")} required value={note} onChange={(e) => setNote(e.target.value)} hint={t("admin.noteHint")} />
            <ErrorBox error={err} />
            <div className="btn-row">
              {r.status === "pending" && <Button variant="success" disabled={note.length < 3} onClick={() => decide("approved")}>{t("admin.approve")}</Button>}
              {r.status === "pending" && <Button variant="danger" disabled={note.length < 3} onClick={() => decide("rejected")}>{t("admin.reject")}</Button>}
              {r.status === "approved" && <Button variant="danger" disabled={note.length < 3} onClick={() => decide("revoked")}>{t("admin.revokeVerification")}</Button>}
            </div>
          </div>
        )}
      </Decide>
    </>
  );
}

function Disputes() {
  const t = useT();
  const qc = useQueryClient();
  const [sel, setSel] = useState<Row | null>(null);
  const [resolution, setResolution] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const { data = [], isLoading } = useQuery({ queryKey: ["admin-disputes"], queryFn: () => get<Row[]>("/admin/disputes") });
  const resolve = async (outcome: "complete_order" | "refund" | "reject_dispute") => {
    setErr(null);
    try {
      await post(`/admin/disputes/${sel!.id}/resolve`, { outcome, resolution });
      qc.invalidateQueries({ queryKey: ["admin-disputes"] });
      setSel(null);
      setResolution("");
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <>
      {isLoading ? <Loading /> : (
        <Table
          rows={data}
          rowKey={(r) => r.id as number}
          onRowClick={setSel}
          empty={<EmptyState icon="⚖️" title={t("empty.disputes")} />}
          columns={[
            { key: "order_number", label: t("orders.number"), render: (r) => s(r.order_number) },
            { key: "reason", label: t("dispute.reason"), render: (r) => t(`dispute.r.${r.reason}`) },
            { key: "description", label: t("common.description"), render: (r) => s(r.description) },
            { key: "status", label: t("common.status"), render: (r) => <StatusBadge s={s(r.status)} /> },
            { key: "created_at", label: t("common.date"), render: (r) => fmt.date(r.created_at as string) },
          ]}
        />
      )}
      <Decide row={sel} title={s(sel?.order_number)} onClose={() => setSel(null)}>
        {() => (
          <div className="form">
            <p>{s(sel?.description)}</p>
            <TextArea label={t("admin.resolution")} required value={resolution} onChange={(e) => setResolution(e.target.value)} />
            <ErrorBox error={err} />
            <div className="btn-row">
              <Button disabled={resolution.length < 5} onClick={() => resolve("complete_order")}>{t("admin.completeOrder")}</Button>
              <Button variant="danger" disabled={resolution.length < 5} onClick={() => resolve("refund")}>{t("admin.refund")}</Button>
              <Button variant="ghost" disabled={resolution.length < 5} onClick={() => resolve("reject_dispute")}>{t("admin.rejectDispute")}</Button>
            </div>
            <p className="muted small">{t("admin.refundNote")}</p>
          </div>
        )}
      </Decide>
    </>
  );
}

function Reviews() {
  const t = useT();
  const qc = useQueryClient();
  const { data = [], isLoading } = useQuery({ queryKey: ["admin-reviews"], queryFn: () => get<Row[]>("/admin/reviews") });
  const [err, setErr] = useState<unknown>(null);
  const mod = async (id: number, status: string) => {
    setErr(null);
    try {
      await post(`/admin/reviews/${id}/moderate`, { status, note: null });
      qc.invalidateQueries({ queryKey: ["admin-reviews"] });
    } catch (e) {
      setErr(e);
    }
  };
  if (isLoading) return <Loading />;
  return (
    <>
      <ErrorBox error={err} />
      <Table
        rows={data}
        rowKey={(r) => r.id as number}
        empty={<EmptyState icon="⭐" title={t("empty.reviews")} />}
        columns={[
          { key: "order_id", label: t("orders.order"), render: (r) => s(r.order_id) },
          { key: "overall", label: t("review.overall"), render: (r) => s(r.overall) },
          { key: "comment", label: t("review.comment"), render: (r) => s(r.comment) },
          { key: "status", label: t("common.status"), render: (r) => <StatusBadge s={s(r.status)} /> },
          {
            key: "act",
            label: "",
            render: (r) => (
              <div className="btn-row">
                {r.status !== "visible" && <Button size="sm" variant="secondary" onClick={() => mod(r.id as number, "visible")}>{t("admin.show")}</Button>}
                {r.status !== "hidden" && <Button size="sm" variant="ghost" onClick={() => mod(r.id as number, "hidden")}>{t("admin.hide")}</Button>}
              </div>
            ),
          },
        ]}
      />
    </>
  );
}

function Anomalies() {
  const t = useT();
  const label = useEnumLabel();
  const { data = [], isLoading } = useQuery({ queryKey: ["admin-anomalies"], queryFn: () => get<Row[]>("/admin/anomalies") });
  if (isLoading) return <Loading />;
  return (
    <Card>
      <p className="muted small">{t("admin.anomalyHint")}</p>
      {!data.length ? (
        <EmptyState icon="🛡️" title={t("empty.anomalies")} />
      ) : (
        <ul className="alert-list">
          {data.map((a) => (
            <li key={String(a.id)} className={`alert-item prio-border-${a.priority}`}>
              <div className="alert-main">
                <PriorityBadge p={String(a.priority)} /> <small className="muted">{label(String(a.category))}</small>
                <strong>{s(a.title)}</strong>
                <p>{s(a.message)}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Audit() {
  const t = useT();
  const [f, setF] = useState({ entity_type: "", action: "", user_id: "" });
  const [applied, setApplied] = useState(f);
  const { data = [], isLoading } = useQuery({ queryKey: ["audit", applied], queryFn: () => get<Row[]>(`/admin/audit-logs${qs(applied)}`) });
  return (
    <>
      <form className="filters" onSubmit={(e) => { e.preventDefault(); setApplied(f); }}>
        <Field label={t("admin.entity")} value={f.entity_type} onChange={(e) => setF({ ...f, entity_type: e.target.value })} />
        <Field label={t("admin.action")} value={f.action} onChange={(e) => setF({ ...f, action: e.target.value })} />
        <Field label={t("admin.userId")} type="number" value={f.user_id} onChange={(e) => setF({ ...f, user_id: e.target.value })} />
        <Button type="submit">{t("common.filter")}</Button>
      </form>
      <p className="muted small">{t("admin.auditHint")}</p>
      {isLoading ? <Loading /> : (
        <Table
          rows={data}
          rowKey={(r) => r.id as number}
          empty={<EmptyState icon="📜" title={t("empty.audit")} />}
          columns={[
            { key: "created_at", label: t("common.date"), render: (r) => fmt.dateTime(r.created_at as string) },
            { key: "user_id", label: t("admin.userId"), render: (r) => s(r.user_id) },
            { key: "action", label: t("admin.action"), render: (r) => <code>{s(r.action)}</code> },
            { key: "entity", label: t("admin.entity"), render: (r) => `${s(r.entity_type)} #${s(r.entity_id)}` },
            { key: "changes", label: t("admin.changes"), render: (r) => <code className="small">{r.after ? JSON.stringify(r.after).slice(0, 120) : "—"}</code> },
          ]}
        />
      )}
    </>
  );
}

function Settings() {
  const t = useT();
  const qc = useQueryClient();
  const { data = [], isLoading } = useQuery({ queryKey: ["admin-settings"], queryFn: () => get<Row[]>("/admin/settings") });
  const [f, setF] = useState({ key: "", value: "{}", description: "" });
  const [err, setErr] = useState<unknown>(null);
  const save = async () => {
    setErr(null);
    try {
      await put(`/admin/settings/${encodeURIComponent(f.key)}`, { value: JSON.parse(f.value), description: f.description || null, is_public: false });
      qc.invalidateQueries({ queryKey: ["admin-settings"] });
      setF({ key: "", value: "{}", description: "" });
    } catch (e) {
      setErr(e instanceof SyntaxError ? new Error(t("admin.invalidJson")) : e);
    }
  };
  if (isLoading) return <Loading />;
  return (
    <>
      <Table
        rows={data}
        rowKey={(r) => String(r.key)}
        empty={<EmptyState icon="⚙️" title={t("empty.settings")} />}
        columns={[
          { key: "key", label: t("admin.key"), render: (r) => <code>{s(r.key)}</code> },
          { key: "value", label: t("admin.value"), render: (r) => <code>{JSON.stringify(r.value)}</code> },
          { key: "description", label: t("common.description"), render: (r) => s(r.description) },
          { key: "edit", label: "", render: (r) => <Button size="sm" variant="ghost" onClick={() => setF({ key: String(r.key), value: JSON.stringify(r.value), description: s(r.description) === "—" ? "" : String(r.description) })}>{t("common.edit")}</Button> },
        ]}
      />
      <Card title={t("admin.editSetting")}>
        <div className="form">
          <Field label={t("admin.key")} value={f.key} onChange={(e) => setF({ ...f, key: e.target.value })} />
          <TextArea label={t("admin.valueJson")} value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} />
          <Field label={t("common.description")} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
          <ErrorBox error={err} />
          <Button onClick={save} disabled={!f.key}>{t("common.save")}</Button>
        </div>
      </Card>
    </>
  );
}
