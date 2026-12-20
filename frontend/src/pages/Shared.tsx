import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { Badge, Button, Card, EmptyState, ErrorBox, Field, Loading, Modal, Notice, PageHeader, PriorityBadge, Select, StatusBadge, Table, Tabs, TextArea } from "../components/ui";
import { Icon } from "../components/Icon";
import { LANGUAGES, useEnumLabel, useI18n, useT } from "../i18n";
import { api, del, fetchBlobUrl, get, patch, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useFarm } from "../lib/farm";
import { fmt } from "../lib/format";
import { discard, flush, retryFailed, useSyncQueue } from "../lib/offline";
import type { Alert } from "../lib/types";
import { useAckAlert } from "./Home";

/* ------------------------------------------------------------------ documents & photos (metadata in PostgreSQL) */

interface Doc {
  id: number;
  kind: string;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  description: string | null;
  created_at: string;
  url: string;
}

export function Documents({ entityType, entityId, canUpload }: { entityType: string; entityId: number; canUpload: boolean }) {
  const t = useT();
  const label = useEnumLabel();
  const qc = useQueryClient();
  const key = ["documents", entityType, entityId];
  const { data = [], isLoading, error } = useQuery({ queryKey: key, queryFn: () => get<Doc[]>(`/documents?entity_type=${entityType}&entity_id=${entityId}`) });
  const [kind, setKind] = useState("document");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [preview, setPreview] = useState<{ url: string; name: string } | null>(null);
  const upload = async (file: File) => {
    setBusy(true);
    setErr(null);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("entity_type", entityType);
      form.append("entity_id", String(entityId));
      form.append("kind", kind);
      await api("/documents", { method: "POST", form });
      qc.invalidateQueries({ queryKey: key });
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };
  const open = async (d: Doc) => {
    try {
      const url = await fetchBlobUrl(`/documents/${d.id}/content`);
      if (d.content_type.startsWith("image/")) setPreview({ url, name: d.original_filename });
      else window.open(url, "_blank", "noopener");
    } catch (e) {
      setErr(e);
    }
  };
  if (isLoading) return <Loading />;
  return (
    <div>
      <ErrorBox error={error || err} />
      {!data.length ? (
        <p className="muted">{t("empty.documents")}</p>
      ) : (
        <ul className="doc-list">
          {data.map((d) => (
            <li key={d.id}>
              <button className="link-btn" onClick={() => open(d)}>
                {d.content_type.startsWith("image/") ? <Icon e="🖼️" /> : <Icon e="📄" />} {d.original_filename}
              </button>
              <small className="muted">
                {label(d.kind)} · {Math.ceil(d.size_bytes / 1024)} KB · {fmt.date(d.created_at)}
              </small>
            </li>
          ))}
        </ul>
      )}
      {canUpload && (
        <div className="inline-form">
          <Select label={t("doc.kind")} value={kind} onChange={(e) => setKind(e.target.value)} options={["document", "photo", "receipt", "invoice", "contract", "report", "certificate"].map((k) => ({ value: k, label: label(k) }))} />
          <label className="btn btn-secondary">
            {busy ? <span className="spinner" /> : <Icon e="📎" />} {t("doc.upload")}
            <input type="file" className="sr-only" accept="image/*,application/pdf" onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
          </label>
        </div>
      )}
      <p className="muted small">{t("doc.immutable")}</p>
      <Modal open={!!preview} onClose={() => setPreview(null)} title={preview?.name || ""} wide>
        {preview && <img src={preview.url} alt={preview.name} className="preview-img" />}
      </Modal>
    </div>
  );
}

/* ------------------------------------------------------------------ alerts */

export function AlertsPage() {
  const t = useT();
  const label = useEnumLabel();
  const { farm } = useFarm();
  const [status, setStatus] = useState<"active" | "resolved" | "all">("active");
  const qc = useQueryClient();
  const { data = [], isLoading, error, refetch } = useQuery({
    queryKey: ["alerts", farm?.id, status],
    queryFn: () => get<Alert[]>(`/alerts?status=${status}${farm ? `&farm_id=${farm.id}` : ""}`),
  });
  const ack = useAckAlert();
  const evaluate = useMutation({
    mutationFn: () => post(`/farms/${farm!.id}/alerts/evaluate`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["alerts"] }),
  });
  return (
    <>
      <PageHeader
        title={t("nav.alerts")}
        subtitle={farm?.name}
        actions={
          farm && (
            <Button variant="secondary" onClick={() => evaluate.mutate()} loading={evaluate.isPending}>
              ↻ {t("alerts.check")}
            </Button>
          )
        }
      />
      <Tabs value={status} onChange={setStatus} tabs={[{ id: "active", label: t("alerts.active") }, { id: "resolved", label: t("alerts.resolved") }, { id: "all", label: t("common.all") }]} />
      <ErrorBox error={error || ack.error || evaluate.error} onRetry={refetch} />
      {isLoading ? (
        <Loading />
      ) : !data.length ? (
        <EmptyState icon="✅" title={t("empty.alerts")} body={t("empty.alertsBody")} />
      ) : (
        <ul className="alert-list">
          {data.map((a) => (
            <li key={a.id} className={`alert-item prio-border-${a.priority}`}>
              <div className="alert-main">
                <div className="alert-top">
                  <PriorityBadge p={a.priority} /> <span className="muted small">{label(a.category)}</span>
                  {a.occurrences > 1 && <span className="muted small"> · ×{a.occurrences}</span>}
                </div>
                <strong>{a.title}</strong>
                <p>{a.message}</p>
                <small className="muted">
                  {t("alerts.firstSeen")} {fmt.dateTime(a.first_seen_at)} · {t("alerts.lastSeen")} {fmt.ago(a.last_seen_at)}
                </small>
              </div>
              <div className="btn-col">
                <StatusBadge s={a.status} />
                {a.status === "open" && (
                  <Button size="sm" variant="secondary" onClick={() => ack.mutate({ id: a.id, action: "acknowledge" })}>
                    {t("alerts.ack")}
                  </Button>
                )}
                {a.status !== "resolved" && (
                  <Button size="sm" variant="ghost" onClick={() => ack.mutate({ id: a.id, action: "resolve" })}>
                    {t("alerts.resolve")}
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/* ------------------------------------------------------------------ notifications */

export function NotificationsPage() {
  const t = useT();
  const qc = useQueryClient();
  const { data = [], isLoading } = useQuery({
    queryKey: ["notifications"],
    queryFn: () => get<{ id: number; category: string; title: string; body: string | null; link: string | null; read_at: string | null; created_at: string }[]>("/notifications"),
  });
  const markAll = useMutation({
    mutationFn: () => post("/notifications/read", []),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["notifications"] });
      qc.invalidateQueries({ queryKey: ["unread"] });
    },
  });
  return (
    <>
      <PageHeader title={t("nav.notifications")} actions={data.some((n) => !n.read_at) && <Button variant="secondary" onClick={() => markAll.mutate()}>{t("notif.markAll")}</Button>} />
      {isLoading ? (
        <Loading />
      ) : !data.length ? (
        <EmptyState icon="✉️" title={t("empty.notifications")} />
      ) : (
        <ul className="notif-list">
          {data.map((n) => (
            <li key={n.id} className={n.read_at ? "" : "unread"}>
              <strong>{n.title}</strong>
              {n.body && <p>{n.body}</p>}
              <small className="muted">{fmt.dateTime(n.created_at)}</small>
              {n.link && (
                <a href={n.link} className="small">
                  {t("common.open")} →
                </a>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/* ------------------------------------------------------------------ offline sync status */

export function SyncPage() {
  const t = useT();
  const q = useSyncQueue();
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const h = () => setOnline(navigator.onLine);
    window.addEventListener("online", h);
    window.addEventListener("offline", h);
    return () => {
      window.removeEventListener("online", h);
      window.removeEventListener("offline", h);
    };
  }, []);
  return (
    <>
      <PageHeader title={t("sync.title")} subtitle={online ? t("sync.online") : t("sync.offlineLong")} actions={<Button onClick={() => flush()} disabled={!online}>↻ {t("sync.now")}</Button>} />
      <Notice>{t("sync.explain")}</Notice>
      {!q.length ? (
        <EmptyState icon="☁️" title={t("empty.sync")} />
      ) : (
        <Table
          rows={q}
          rowKey={(o) => o.client_ref}
          columns={[
            { key: "label", label: t("sync.record") },
            { key: "created_at", label: t("sync.created"), render: (o) => fmt.dateTime(o.created_at) },
            { key: "status", label: t("common.status"), render: (o) => <StatusBadge s={o.status} /> },
            { key: "error", label: t("sync.error"), render: (o) => (o.status === "failed" ? o.error : "") },
            {
              key: "act",
              label: "",
              render: (o) =>
                o.status === "failed" ? (
                  <div className="btn-row">
                    <Button size="sm" variant="secondary" onClick={() => retryFailed(o.client_ref)}>
                      {t("common.retry")}
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => discard(o.client_ref)}>
                      {t("sync.discard")}
                    </Button>
                  </div>
                ) : null,
            },
          ]}
        />
      )}
    </>
  );
}

/* ------------------------------------------------------------------ profile & security */

interface Session {
  id: number;
  device_name: string | null;
  ip_address: string | null;
  created_at: string;
  last_used_at: string;
  current: boolean;
}

export function ProfilePage() {
  const t = useT();
  const { lang, setLang } = useI18n();
  const { user, refreshUser, logout, hasRole } = useAuth();
  const qc = useQueryClient();
  const [params] = useSearchParams();
  const wanted = params.get("tab");
  const [tab, setTab] = useState<"profile" | "security" | "verification">(wanted === "security" || wanted === "verification" ? wanted : "profile");
  // the account menu links here with ?tab=security; follow it when the link is used while already on this page
  useEffect(() => {
    if (wanted === "security" || wanted === "verification" || wanted === "profile") setTab(wanted);
  }, [wanted]);
  const [f, setF] = useState({ full_name: user?.full_name || "", email: user?.email || "", phone: user?.phone || "" });
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [pw, setPw] = useState({ current_password: "", new_password: "" });
  const [code, setCode] = useState<{ channel: "email" | "phone"; dev?: string | null } | null>(null);
  const [codeValue, setCodeValue] = useState("");
  const [vf, setVf] = useState({ verification_type: "identity", note: "" });
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: () => get<Session[]>("/auth/sessions"), enabled: tab === "security" });
  const verifs = useQuery({
    queryKey: ["my-verifications"],
    queryFn: () => get<{ id: number; verification_type: string; status: string; created_at: string; decision_note?: string | null }[]>("/verifications/me"),
    enabled: tab === "verification",
  });
  if (!user) return null;
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setErr(null);
    setMsg(null);
    try {
      await fn();
      setMsg(ok);
    } catch (e) {
      setErr(e);
    }
  };
  const saveProfile = (e: FormEvent) => {
    e.preventDefault();
    run(async () => {
      await patch("/auth/me", { full_name: f.full_name, email: f.email || null, phone: f.phone || null, preferred_language: lang });
      await refreshUser();
    }, t("common.saved"));
  };
  const addRole = (role: string) =>
    run(async () => {
      await post("/auth/me/roles", { role });
      await refreshUser();
      qc.invalidateQueries();
    }, t("profile.roleAdded"));
  const requestCode = (channel: "email" | "phone") =>
    run(async () => {
      const r = await post<{ detail: string; dev_code?: string | null }>(`/auth/verify/${channel}/request`);
      setCode({ channel, dev: r.dev_code });
    }, t("profile.codeSent"));
  const confirmCode = (e: FormEvent) => {
    e.preventDefault();
    if (!code) return;
    run(async () => {
      await post(`/auth/verify/${code.channel}/confirm`, { code: codeValue });
      setCode(null);
      setCodeValue("");
      await refreshUser();
    }, t("profile.verified"));
  };
  return (
    <>
      <PageHeader title={t("nav.profile")} subtitle={user.full_name} actions={<Button variant="secondary" onClick={() => logout()}>{t("auth.logout")}</Button>} />
      <Tabs value={tab} onChange={(v) => { setTab(v); setMsg(null); setErr(null); }} tabs={[{ id: "profile", label: t("profile.tab.profile") }, { id: "security", label: t("profile.tab.security") }, { id: "verification", label: t("profile.tab.verification") }]} />
      {msg && <Notice tone="success">{msg}</Notice>}
      <ErrorBox error={err} />
      {tab === "profile" && (
        <div className="grid-2">
          <Card title={t("profile.details")}>
            <form onSubmit={saveProfile} className="form">
              <Field label={t("auth.fullName")} required value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} />
              <Field label={t("auth.email")} type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />
              <Field label={t("auth.phone")} type="tel" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} />
              <Select label={t("profile.language")} value={lang} onChange={(e) => setLang(e.target.value)} options={LANGUAGES.map((l) => ({ value: l.code, label: l.label }))} hint={t("profile.languageHint")} />
              <Button type="submit">{t("common.save")}</Button>
            </form>
          </Card>
          <Card title={t("profile.roles")}>
            <div className="badge-row">
              {user.roles.map((r) => (
                <Badge key={r} tone="good">{t(`role.${r}`)}</Badge>
              ))}
            </div>
            <p className="muted small">{t("profile.addRoleHint")}</p>
            <div className="btn-row">
              {(["farm_owner", "buyer", "seller", "veterinarian"] as const)
                .filter((r) => !hasRole(r))
                .map((r) => (
                  <Button key={r} variant="secondary" onClick={() => addRole(r)}>
                    <Icon e="➕" /> {t(`role.${r}`)}
                  </Button>
                ))}
            </div>
          </Card>
        </div>
      )}
      {tab === "security" && (
        <div className="grid-2">
          <Card title={t("profile.changePassword")}>
            <form
              className="form"
              onSubmit={(e) => {
                e.preventDefault();
                run(() => post("/auth/change-password", pw), t("profile.passwordChanged")).then(() => { setPw({ current_password: "", new_password: "" }); refreshUser(); });
              }}
            >
              {user.has_password === false ? (
                <p className="muted small">{t("profile.noPasswordYet")}</p>
              ) : (
                <Field label={t("profile.currentPassword")} type="password" autoComplete="current-password" required value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} />
              )}
              <Field label={t("auth.newPassword")} type="password" autoComplete="new-password" minLength={8} required value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} />
              <Button type="submit">{t("profile.changePassword")}</Button>
            </form>
          </Card>
          <Card title={t("profile.sessions")}>
            {sessions.isLoading ? (
              <Loading />
            ) : (
              <ul className="plain-list">
                {(sessions.data || []).map((s) => (
                  <li key={s.id} className="row-between">
                    <span>
                      <strong>{s.device_name || t("profile.unknownDevice")}</strong> {s.current && <StatusBadge s="active" />}
                      <br />
                      <small className="muted">
                        {s.ip_address || ""} · {t("profile.lastUsed")} {fmt.ago(s.last_used_at)}
                      </small>
                    </span>
                    {!s.current && (
                      <Button size="sm" variant="ghost" onClick={() => run(async () => { await del(`/auth/sessions/${s.id}`); sessions.refetch(); }, t("profile.sessionRevoked"))}>
                        {t("profile.revoke")}
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}
      {tab === "verification" && (
        <div className="grid-2">
          <Card title={t("profile.contactVerification")}>
            <ul className="plain-list">
              <li className="row-between">
                <span>
                  {t("auth.email")}: {user.email || "—"} {user.email_verified_at ? <StatusBadge s="verified" /> : null}
                </span>
                {user.email && !user.email_verified_at && <Button size="sm" variant="secondary" onClick={() => requestCode("email")}>{t("profile.verify")}</Button>}
              </li>
              <li className="row-between">
                <span>
                  {t("auth.phone")}: {user.phone || "—"} {user.phone_verified_at ? <StatusBadge s="verified" /> : null}
                </span>
                {user.phone && !user.phone_verified_at && <Button size="sm" variant="secondary" onClick={() => requestCode("phone")}>{t("profile.verify")}</Button>}
              </li>
            </ul>
            {code && (
              <form onSubmit={confirmCode} className="inline-form">
                {code.dev && <Notice tone="warn">{t("auth.devCode", { code: code.dev })}</Notice>}
                <Field label={t("auth.code")} inputMode="numeric" required value={codeValue} onChange={(e) => setCodeValue(e.target.value)} />
                <Button type="submit">{t("profile.confirm")}</Button>
              </form>
            )}
          </Card>
          <Card title={t("profile.trustVerification")}>
            <p className="muted small">{t("profile.trustHint")}</p>
            <form
              className="form"
              onSubmit={(e) => {
                e.preventDefault();
                run(async () => {
                  await post("/verifications", { verification_type: vf.verification_type, note: vf.note || null });
                  verifs.refetch();
                }, t("profile.verificationRequested"));
              }}
            >
              <Select
                label={t("profile.verificationType")}
                value={vf.verification_type}
                onChange={(e) => setVf({ ...vf, verification_type: e.target.value })}
                options={["identity", "farm", "business", "supplier", "veterinarian"].map((x) => ({ value: x, label: t(`verif.${x}`) }))}
              />
              <TextArea label={t("common.notes")} value={vf.note} onChange={(e) => setVf({ ...vf, note: e.target.value })} />
              <Button type="submit">{t("profile.requestVerification")}</Button>
            </form>
            <Table
              rows={verifs.data || []}
              rowKey={(v) => v.id}
              empty={<p className="muted">{t("empty.verifications")}</p>}
              columns={[
                { key: "verification_type", label: t("profile.verificationType"), render: (v) => t(`verif.${v.verification_type}`) },
                { key: "status", label: t("common.status"), render: (v) => <StatusBadge s={v.status} /> },
                { key: "created_at", label: t("common.date"), render: (v) => fmt.date(v.created_at) },
              ]}
            />
          </Card>
        </div>
      )}
    </>
  );
}

export function NotFoundPage() {
  const t = useT();
  return <EmptyState icon="🧭" title={t("common.notFound")} />;
}


