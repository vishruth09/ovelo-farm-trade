/** Admin: review business buyers. Verifying needs a written note of what was checked; nothing auto-verifies. */
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText } from "lucide-react";
import { Button, Card, EmptyState, ErrorBox, Loading, Modal, Notice, Select, Table, TextArea } from "./ui";
import { useT } from "../i18n";
import { fetchBlobUrl, get, post } from "../lib/api";
import { fmt } from "../lib/format";
import { BuyerStatusBadge, type BuyerProfile, type BuyerStatus } from "../pages/Buyer";

interface Row {
  user_id: number;
  full_name: string | null;
  business_name: string | null;
  buyer_type: string;
  tax_id: string | null;
  district: string | null;
  state: string | null;
  verification_status: BuyerStatus;
  submitted_at: string | null;
}
type Detail = BuyerProfile & { allowed: string[]; history: { id: number; from_status: string; to_status: BuyerStatus; note: string | null; evidence: string | null; created_at: string }[] };

export function AdminBuyers() {
  const t = useT();
  const [status, setStatus] = useState("pending");
  const [sel, setSel] = useState<number | null>(null);
  const { data = [], isLoading, error, refetch } = useQuery({ queryKey: ["admin-buyers", status], queryFn: () => get<Row[]>(`/admin/buyers?status=${status}`) });
  return (
    <>
      <Select label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)}
        options={["pending", "needs_info", "verified", "rejected", "suspended", "not_submitted", "all"].map((x) => ({ value: x, label: x === "all" ? t("vw.all") : t(`bw.status.${x}`) }))} />
      <p className="muted small">{t("bw.adminHint")}</p>
      {isLoading ? <Loading /> : error ? <ErrorBox error={error} onRetry={refetch} /> : (
        <Table
          rows={data}
          rowKey={(r) => r.user_id}
          onRowClick={(r) => setSel(r.user_id)}
          empty={<EmptyState icon="🏪" title={t("bw.adminEmpty")} />}
          columns={[
            { key: "business", label: t("bw.businessName"), render: (r) => r.business_name || "—" },
            { key: "who", label: t("auth.fullName"), render: (r) => r.full_name || "—" },
            { key: "type", label: t("bw.buyerType"), render: (r) => t(`bw.type.${r.buyer_type}`) },
            { key: "gst", label: t("bw.gstin"), render: (r) => r.tax_id || "—" },
            { key: "status", label: t("common.status"), render: (r) => <BuyerStatusBadge s={r.verification_status} /> },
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
  const { data, isLoading, error } = useQuery({ queryKey: ["admin-buyer", id], queryFn: () => get<Detail>(`/admin/buyers/${id}`) });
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
      await post(`/admin/buyers/${id}/decide`, { decision, note, evidence: evidence || null });
      qc.invalidateQueries({ queryKey: ["admin-buyers"] });
      qc.invalidateQueries({ queryKey: ["admin-buyer", id] });
      onClose();
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(null);
    }
  };
  return (
    <Modal open title={data ? data.business_name || data.full_name : t("vw.review")} onClose={onClose} wide>
      {isLoading ? <Loading /> : error ? <ErrorBox error={error} /> : data && (
        <div className="vw-review">
          <p><BuyerStatusBadge s={data.verification_status} /> {data.status_note && <span className="muted"> · {data.status_note}</span>}</p>
          <dl className="vw-dl vw-dl-wide">
            <div><dt>{t("bw.businessName")}</dt><dd>{data.business_name || "—"}</dd></div>
            <div><dt>{t("vw.accountName")}</dt><dd>{data.full_name}</dd></div>
            <div><dt>{t("bw.buyerType")}</dt><dd>{data.buyer_type ? t(`bw.type.${data.buyer_type}`) : "—"}</dd></div>
            <div><dt>{t("bw.gstin")}</dt><dd>{data.tax_id || "—"}</dd></div>
            <div><dt>{t("bw.regNo")}</dt><dd>{data.business_registration_number || "—"}</dd></div>
            <div><dt>{t("vw.contact")}</dt><dd>{[data.contact_phone || data.phone, data.email].filter(Boolean).join(" · ") || "—"}</dd></div>
            <div><dt>{t("market.location")}</dt><dd>{[data.city, data.district, data.state, data.pincode].filter(Boolean).join(", ") || "—"}</dd></div>
            <div><dt>{t("bw.billingAddress")}</dt><dd>{data.billing_address || "—"}</dd></div>
          </dl>
          <Card title={t("bw.documents")}>
            {!data.documents?.length ? <p className="muted">{t("vw.noFile")}</p> : (
              <ul className="vw-results">
                {data.documents.map((d) => (
                  <li key={d.id}><span><small className="muted">{d.filename}</small></span>
                    <Button size="sm" variant="outline" onClick={() => open(d.id)}><FileText size={14} aria-hidden /> {t("vw.openDoc")}</Button></li>
                ))}
              </ul>
            )}
          </Card>
          {data.allowed.length > 0 ? (
            <>
              <Notice tone="warn">{t("bw.adminWarn")}</Notice>
              <TextArea label={t("bw.noteToBuyer")} value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={1000} required />
              <TextArea label={t("vw.evidence")} hint={t("bw.evidenceHint")} value={evidence} onChange={(e) => setEvidence(e.target.value)} rows={2} maxLength={2000} />
              {err ? <ErrorBox error={err} /> : null}
              <div className="modal-actions">
                {data.allowed.map((d) => (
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
                    <BuyerStatusBadge s={e.to_status} /> <small className="muted">{fmt.dateTime(e.created_at)}</small>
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
