/** Admin: review veterinarian credentials. Verifying needs a written note of what was checked; nothing auto-verifies. */
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText } from "lucide-react";
import { Button, Card, EmptyState, ErrorBox, Loading, Modal, Notice, Select, Table, TextArea } from "./ui";
import { useT } from "../i18n";
import { fetchBlobUrl, get, post } from "../lib/api";
import { fmt } from "../lib/format";
import { VetStatusBadge, type VetProfile, type VetStatus } from "../pages/Vet";

type Row = VetProfile & { profile_id: number };
type Detail = Row & { history: { id: number; from_status: string; to_status: VetStatus; note: string | null; evidence: string | null; actor: string | null; created_at: string }[] };
const DECISIONS: Record<string, ("verified" | "needs_info" | "rejected" | "suspended")[]> = {
  pending: ["verified", "needs_info", "rejected"], verified: ["suspended"], expired: ["suspended"], suspended: ["verified"],
};

export function AdminVets() {
  const t = useT();
  const [status, setStatus] = useState("pending");
  const [sel, setSel] = useState<number | null>(null);
  const { data = [], isLoading, error, refetch } = useQuery({ queryKey: ["admin-vets", status], queryFn: () => get<Row[]>(`/admin/vets?status=${status}`) });
  return (
    <>
      <Select label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)}
        options={["pending", "needs_info", "verified", "rejected", "suspended", "not_submitted", "all"].map((x) => ({ value: x, label: x === "all" ? t("vw.all") : t(`vw.status.${x}`) }))} />
      <p className="muted small">{t("vw.adminHint")}</p>
      {isLoading ? <Loading /> : error ? <ErrorBox error={error} onRetry={refetch} /> : (
        <Table
          rows={data}
          rowKey={(r) => r.profile_id}
          onRowClick={(r) => setSel(r.profile_id)}
          empty={<EmptyState icon="🩺" title={t("vw.adminEmpty")} />}
          columns={[
            { key: "name", label: t("auth.fullName"), render: (r) => r.legal_name || r.full_name },
            { key: "qualification", label: t("vw.field.qualification"), render: (r) => r.qualification || "—" },
            { key: "reg", label: t("vw.field.registration_number"), render: (r) => r.registration_number ? `${r.registration_number} · ${r.registration_council || "—"}` : "—" },
            { key: "status", label: t("common.status"), render: (r) => <VetStatusBadge s={r.verification_status} /> },
            { key: "submitted", label: t("vw.submittedAt"), render: (r) => (r.submitted_at ? fmt.date(r.submitted_at) : "—") },
          ]}
        />
      )}
      {sel !== null && <ReviewModal id={sel} onClose={() => setSel(null)} />}
    </>
  );
}

function ReviewModal({ id, onClose }: { id: number; onClose: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery({ queryKey: ["admin-vet", id], queryFn: () => get<Detail>(`/admin/vets/${id}`) });
  const [note, setNote] = useState("");
  const [evidence, setEvidence] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const open = async (docId: number) => {
    try {
      window.open(await fetchBlobUrl(`/documents/${docId}/content`), "_blank", "noopener");
    } catch (e) {
      setErr(e);
    }
  };
  const decide = async (decision: string) => {
    setBusy(decision);
    setErr(null);
    try {
      await post(`/admin/vets/${id}/decide`, { decision, note, evidence: evidence || null });
      qc.invalidateQueries({ queryKey: ["admin-vets"] });
      qc.invalidateQueries({ queryKey: ["admin-vet", id] });
      onClose();
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(null);
    }
  };
  const docs = data ? [["certificate", data.certificate], ["photo", data.photo], ["signature", data.signature], ...(data.supporting_documents || []).map((d) => ["supporting", d] as const)] as const : [];
  const allowed = data ? DECISIONS[data.verification_status] || [] : [];
  return (
    <Modal open title={data ? `${data.legal_name || data.full_name}` : t("vw.review")} onClose={onClose} wide>
      {isLoading ? <Loading /> : error ? <ErrorBox error={error} /> : data && (
        <div className="vw-review">
          <p><VetStatusBadge s={data.verification_status} /> {data.status_note && <span className="muted"> · {data.status_note}</span>}</p>
          <dl className="vw-dl vw-dl-wide">
            <div><dt>{t("vw.field.legal_name")}</dt><dd>{data.legal_name || "—"}</dd></div>
            <div><dt>{t("vw.accountName")}</dt><dd>{data.full_name}</dd></div>
            <div><dt>{t("vw.field.qualification")}</dt><dd>{data.qualification || "—"}</dd></div>
            <div><dt>{t("vw.field.registration_number")}</dt><dd>{data.registration_number || "—"}</dd></div>
            <div><dt>{t("vw.field.registration_council")}</dt><dd>{data.registration_council || "—"}</dd></div>
            <div><dt>{t("vw.field.registration_valid_until")}</dt><dd>{data.registration_valid_until ? fmt.date(data.registration_valid_until) : t("vw.notGiven")}</dd></div>
            <div><dt>{t("vw.field.experience_years")}</dt><dd>{data.experience_years ?? "—"}</dd></div>
            <div><dt>{t("vw.contact")}</dt><dd>{[data.phone, data.email].filter(Boolean).join(" · ") || "—"}</dd></div>
            <div><dt>{t("vw.clinic")}</dt><dd>{[data.clinic_name, data.district, data.state].filter(Boolean).join(", ") || "—"}</dd></div>
          </dl>
          <Card title={t("vw.secDocuments")}>
            {docs.filter(([, d]) => d).length === 0 ? <p className="muted">{t("vw.noFile")}</p> : (
              <ul className="vw-results">
                {docs.filter(([, d]) => d).map(([k, d]) => (
                  <li key={d!.id}><span><strong>{t(`vw.docKind.${k}`)}</strong> <small className="muted">{d!.filename}</small></span>
                    <Button size="sm" variant="outline" onClick={() => open(d!.id)}><FileText size={14} aria-hidden /> {t("vw.openDoc")}</Button></li>
                ))}
              </ul>
            )}
          </Card>
          {allowed.length > 0 ? (
            <>
              <Notice tone="warn">{t("vw.adminWarn")}</Notice>
              <TextArea label={t("vw.noteToVet")} value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={1000} required />
              <TextArea label={t("vw.evidence")} hint={t("vw.evidenceHint")} value={evidence} onChange={(e) => setEvidence(e.target.value)} rows={2} maxLength={2000} />
              {err ? <ErrorBox error={err} /> : null}
              <div className="modal-actions">
                {allowed.map((d) => (
                  <Button key={d} variant={d === "verified" ? "success" : d === "needs_info" ? "outline" : "danger"} loading={busy === d}
                    disabled={note.trim().length < 3 || (d === "verified" && evidence.trim().length < 10)} onClick={() => decide(d)}>
                    {t(`vw.decide.${d}`)}
                  </Button>
                ))}
              </div>
            </>
          ) : <p className="muted">{t("vw.noDecision")}</p>}
          <Card title={t("vw.history")}>
            {!data.history.length ? <p className="muted">{t("vw.noHistoryYet")}</p> : (
              <ol className="vw-timeline">
                {data.history.map((e) => (
                  <li key={e.id}>
                    <VetStatusBadge s={e.to_status} /> <small className="muted">{fmt.dateTime(e.created_at)}{e.actor ? ` · ${e.actor}` : ""}</small>
                    {e.note && <p>{e.note}</p>}
                    {e.evidence && <p className="muted small">{t("vw.evidence")}: {e.evidence}</p>}
                  </li>
                ))}
              </ol>
            )}
          </Card>
        </div>
      )}
    </Modal>
  );
}
