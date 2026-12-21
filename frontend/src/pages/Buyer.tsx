/**
 * Buyer workspace: dashboard, profile and business verification, delivery addresses, saved items and alerts,
 * supplier discovery and supplier profiles. Every figure comes from the server.
 */
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BadgeCheck, Bell, Bookmark, BookmarkCheck, Building2, CircleAlert, IndianRupee, MapPin, PackageCheck,
  Receipt, Search, ShoppingBasket, Sparkles, Store, Trash2, Truck, Upload, Users,
} from "lucide-react";
import { Badge, Button, Card, Check, EmptyState, ErrorBox, Field, LinkButton, Loading, Modal, Notice, PageHeader, Select, Stat, Tabs, TextArea } from "../components/ui";
import { useEnumLabel, useT } from "../i18n";
import { api, del, fetchBlobUrl, get, patch, post, put, qs } from "../lib/api";
import { useAuth } from "../lib/auth";
import { fmt } from "../lib/format";
import type { Listing } from "../lib/types";
import { Stars } from "./Market";
import { RoleGreeting } from "../components/RoleBadge";
import { CategoryIcon, ListingCard, Section, SkeletonCards, categoryIndex, useCanBuy, useCategories, useSaveListing } from "./Shop";

/* ------------------------------------------------------------------ types */

export type BuyerStatus = "not_submitted" | "pending" | "needs_info" | "verified" | "rejected" | "suspended";

export const BUYER_TYPES = ["individual", "retailer", "wholesaler", "distributor", "horeca", "supermarket", "processor", "institution", "farm_owner", "trader"] as const;

interface Doc {
  id: number;
  filename: string;
  content_type: string;
  url: string;
}

export interface BuyerProfile {
  user_id: number;
  full_name: string;
  email: string | null;
  phone: string | null;
  exists: boolean;
  is_commercial: boolean;
  verification_status: BuyerStatus;
  checklist: { key: string; done: boolean }[];
  address_count: number;
  buyer_type?: string;
  business_name?: string | null;
  tax_id?: string | null;
  business_registration_number?: string | null;
  contact_phone?: string | null;
  city?: string | null;
  district?: string | null;
  state?: string | null;
  pincode?: string | null;
  billing_address?: string | null;
  preferred_categories?: string[];
  preferred_locations?: string[];
  preferred_language?: string | null;
  purchase_volume_note?: string | null;
  document_ids?: number[];
  documents?: Doc[];
  status_note?: string | null;
  submitted_at?: string | null;
  verified_at?: string | null;
  missing_for_review?: string[];
  notice?: string | null;
}

interface Dashboard {
  generated_at: string;
  profile: { exists: boolean; buyer_type: string | null; is_commercial: boolean; business_name: string | null; verification_status: BuyerStatus; checklist: { key: string; done: boolean }[] };
  is_new: boolean;
  marketplace_listings: number;
  metrics: { active_orders: number; upcoming_deliveries: number; completed_purchases: number; month_spend: string; outstanding_payments: string; suppliers_used: number; saved_products: number; saved_suppliers: number; alerts: number; cart_lines: number; payments_awaiting_provider: number };
  upcoming: { order_id: number; order_number: string; status: string; fulfillment: string; total: string; placed_at: string }[];
  actions: { kind: "confirm_delivery" | "payment_due"; order_id: number; order_number: string; total: string; at: string }[];
  recently_added: Listing[];
  recommended: Listing[];
  recommended_basis: string[];
  recently_viewed: Listing[];
}

export interface Supplier {
  seller_id: number;
  business_name: string;
  seller_type: string;
  description: string | null;
  district: string | null;
  state: string | null;
  badges: string[];
  rating: { average: string | null; reviews: number; completed_orders: number };
  active_listings: number;
  categories: string[];
  delivers: boolean;
  saved: boolean;
}

export function BuyerStatusBadge({ s }: { s: BuyerStatus }) {
  const t = useT();
  const tone = s === "verified" ? "good" : s === "pending" ? "info" : s === "needs_info" ? "warn" : s === "rejected" || s === "suspended" ? "bad" : "neutral";
  return <Badge tone={tone}>{t(`bw.status.${s}`)}</Badge>;
}

/* ------------------------------------------------------------------ dashboard */

export function BuyerHome() {
  const t = useT();
  const label = useEnumLabel();
  const nav = useNavigate();
  const toggleSave = useSaveListing();
  const { data: tree } = useCategories();
  const cats = useMemo(() => categoryIndex(tree), [tree]);
  const { data: d, isLoading, error, refetch } = useQuery({ queryKey: ["buyer-dashboard"], queryFn: () => get<Dashboard>("/buyer/dashboard") });
  if (isLoading) return <Loading />;
  if (error || !d) return <ErrorBox error={error} onRetry={() => refetch()} />;
  const m = d.metrics;
  const done = d.profile.checklist.filter((c) => c.done).length;
  const setupLeft = d.profile.checklist.length - done;
  const commercial = d.profile.is_commercial;
  return (
    <>
      <div className="dash-head">
        <div>
          <RoleGreeting />
          <p className="greet-date">
            {fmt.date(d.generated_at)}
            {d.profile.business_name ? ` · ${d.profile.business_name}` : ""}
          </p>
        </div>
      </div>

      {(!d.profile.exists || setupLeft > 0) && (
        <Card className="bw-setup" title={d.profile.exists ? t("bw.finishSetup") : t("bw.welcomeTitle")} subtitle={d.profile.exists ? t("vw.profileProgress", { done, total: d.profile.checklist.length }) : t("bw.welcomeBody")}>
          <div className="vw-progress">
            <div className="vw-progress-bar" role="progressbar" aria-valuemin={0} aria-valuemax={d.profile.checklist.length} aria-valuenow={done}>
              <span style={{ width: `${(done / Math.max(1, d.profile.checklist.length)) * 100}%` }} />
            </div>
          </div>
          <ul className="vw-checklist">
            {d.profile.checklist.map((c) => (
              <li key={c.key} className={c.done ? "is-done" : ""}>
                <span className="vw-tick" aria-hidden="true">
                  {c.done ? "✓" : ""}
                </span>
                {t(`bw.check.${c.key}`)}
                <span className="sr-only">{c.done ? t("vw.done") : t("vw.todo")}</span>
              </li>
            ))}
          </ul>
          <div className="vw-actions">
            <LinkButton to="/buyer/profile">{d.profile.exists ? t("bw.completeProfile") : t("bw.setUpProfile")}</LinkButton>
            <LinkButton to="/market" variant="secondary">
              {t("shop.browse")}
            </LinkButton>
          </div>
        </Card>
      )}

      <div className={`stats ${commercial ? "stats-6" : "stats-4"}`}>
        <Stat label={t("bw.stat.active")} value={fmt.int(m.active_orders)} icon={Receipt} to="/orders" />
        <Stat label={t("bw.stat.upcoming")} value={fmt.int(m.upcoming_deliveries)} icon={Truck} to="/orders" />
        <Stat label={t("bw.stat.monthSpend")} value={fmt.money(m.month_spend)} hint={t("bw.stat.monthSpendHint")} icon={IndianRupee} />
        <Stat label={t("bw.stat.outstanding")} value={fmt.money(m.outstanding_payments)} hint={t("bw.stat.outstandingHint")} icon={CircleAlert} tone={Number(m.outstanding_payments) > 0 ? "warn" : undefined} to="/orders" />
        {commercial && <Stat label={t("bw.stat.suppliers")} value={fmt.int(m.suppliers_used)} hint={t("bw.stat.savedSuppliers", { n: m.saved_suppliers })} icon={Users} to="/saved?tab=suppliers" />}
        {commercial && <Stat label={t("bw.stat.completed")} value={fmt.int(m.completed_purchases)} icon={PackageCheck} to="/orders" />}
      </div>

      <div className="vw-quick" role="group" aria-label={t("vw.quickActions")}>
        <LinkButton to="/market">
          <Search size={16} aria-hidden="true" /> {t("shop.browse")}
        </LinkButton>
        <LinkButton to="/market/suppliers" variant="secondary">
          <Store size={16} aria-hidden="true" /> {t("shop.findSuppliers")}
        </LinkButton>
        {m.cart_lines > 0 && (
          <LinkButton to="/cart" variant="secondary">
            <ShoppingBasket size={16} aria-hidden="true" /> {t("bw.openCart", { n: m.cart_lines })}
          </LinkButton>
        )}
        <LinkButton to="/orders" variant="secondary">
          <Truck size={16} aria-hidden="true" /> {t("bw.trackOrders")}
        </LinkButton>
        <Button variant="secondary" onClick={() => window.dispatchEvent(new CustomEvent("ovelo:open-ai"))}>
          <Sparkles size={16} aria-hidden="true" /> {t("vw.qa.ai")}
        </Button>
      </div>

      {(d.actions.length > 0 || d.upcoming.length > 0) && (
        <div className="grid-2">
          <Card title={t("bw.needsYou")} subtitle={t("bw.needsYouSub")}>
            {d.actions.length ? (
              <ul className="vw-attention">
                {d.actions.map((a) => (
                  <li key={`${a.kind}-${a.order_id}`}>
                    <Badge tone={a.kind === "payment_due" ? "warn" : "info"}>{t(`bw.action.${a.kind}`)}</Badge>
                    <Link className="vw-link" to={`/orders/${a.order_id}`}>
                      {a.order_number} · {fmt.money(a.total)}
                    </Link>
                    <small className="muted">{fmt.ago(a.at)}</small>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">{t("bw.nothingPending")}</p>
            )}
          </Card>
          <Card title={t("bw.upcomingTitle")} subtitle={t("bw.upcomingSub")}>
            {d.upcoming.length ? (
              <ul className="vw-farm-mini">
                {d.upcoming.map((o) => (
                  <li key={o.order_id}>
                    <Link className="vw-link" to={`/orders/${o.order_id}`}>
                      <strong>{o.order_number}</strong>
                      <span className="small muted">{label(o.status)}</span>
                    </Link>
                    <span className="vw-farm-mini-stats">
                      {t(`market.${o.fulfillment}`)} · {fmt.money(o.total)}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">{t("bw.noUpcoming")}</p>
            )}
          </Card>
        </div>
      )}

      <Section title={t("bw.shopByCategory")}>
        <div className="bw-cat-grid">
          {(tree || []).map((c) => (
            <button key={c.code} type="button" className="bw-cat" onClick={() => nav(`/market${qs({ category: c.code })}`)}>
              <span className="shop-cat-icon">
                <CategoryIcon code={c.code} />
              </span>
              <span>
                <strong>{c.name}</strong>
                <small>{c.active_listings ? t("bw.listingsN", { n: c.active_listings }) : t("bw.noListingsYet")}</small>
              </span>
            </button>
          ))}
        </div>
      </Section>

      {d.recommended.length > 0 && (
        <Section title={t("bw.recommended")} action={<span className="small muted">{t("bw.recommendedWhy", { basis: d.recommended_basis.map((b) => t(`bw.basis.${b}`)).join(" + ") })}</span>}>
          <div className="shop-grid">
            {d.recommended.slice(0, 4).map((l) => (
              <ListingCard key={l.id} l={l} cats={cats} onToggleSave={toggleSave} />
            ))}
          </div>
        </Section>
      )}

      {d.recently_viewed.length > 0 && (
        <Section title={t("bw.recentlyViewed")} action={<Link className="vw-link small" to="/saved?tab=recent">{t("vw.seeAll")}</Link>}>
          <div className="shop-grid">
            {d.recently_viewed.slice(0, 4).map((l) => (
              <ListingCard key={l.id} l={l} cats={cats} onToggleSave={toggleSave} />
            ))}
          </div>
        </Section>
      )}

      <Section title={t("bw.recentlyAdded")} action={d.recently_added.length ? <Link className="vw-link small" to="/market?sort=newest">{t("vw.seeAll")}</Link> : undefined}>
        {d.recently_added.length ? (
          <div className="shop-grid">
            {d.recently_added.slice(0, 8).map((l) => (
              <ListingCard key={l.id} l={l} cats={cats} onToggleSave={toggleSave} />
            ))}
          </div>
        ) : (
          <EmptyState
            icon="🛒"
            title={t("bw.marketEmpty")}
            body={t("bw.marketEmptyBody")}
            action={
              <div className="vw-actions">
                <LinkButton to="/saved?tab=searches">
                  <Bell size={15} aria-hidden="true" /> {t("bw.setAlert")}
                </LinkButton>
                <LinkButton to="/market/suppliers" variant="secondary">
                  {t("shop.findSuppliers")}
                </LinkButton>
              </div>
            }
          />
        )}
      </Section>
      <p className="small muted bw-later">{t("bw.comingStages")}</p>
    </>
  );
}

/* ------------------------------------------------------------------ profile & verification */

function DocList({ docs, onRemove }: { docs: Doc[]; onRemove?: (id: number) => void }) {
  const t = useT();
  const open = async (d: Doc) => {
    const url = await fetchBlobUrl(d.url.replace(/^\/api\/v1/, ""));
    window.open(url, "_blank", "noopener");
  };
  if (!docs.length) return <p className="small muted">{t("vw.noFile")}</p>;
  return (
    <ul className="bw-docs">
      {docs.map((d) => (
        <li key={d.id}>
          <button type="button" className="vw-link" onClick={() => open(d)}>
            {d.filename}
          </button>
          {onRemove && (
            <button type="button" className="icon-btn" aria-label={t("bw.removeDoc", { f: d.filename })} onClick={() => onRemove(d.id)}>
              <Trash2 size={15} />
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}

export function BuyerProfilePage() {
  const t = useT();
  const qc = useQueryClient();
  const { user } = useAuth();
  const { data: tree } = useCategories();
  const { data: p, isLoading, error } = useQuery({ queryKey: ["buyer-profile"], queryFn: () => get<BuyerProfile>("/buyer/profile") });
  const { data: history = [] } = useQuery({ queryKey: ["buyer-verif-history"], queryFn: () => get<{ id: number; from_status: string; to_status: string; note: string | null; created_at: string }[]>("/buyer/verification/history") });
  const [f, setF] = useState<Record<string, string>>({});
  const [catsSel, setCatsSel] = useState<string[]>([]);
  const [docs, setDocs] = useState<Doc[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [confirm, setConfirm] = useState(false);
  useEffect(() => {
    if (!p) return;
    setF({
      buyer_type: p.buyer_type || "individual",
      business_name: p.business_name || "",
      tax_id: p.tax_id || "",
      business_registration_number: p.business_registration_number || "",
      contact_phone: p.contact_phone || user?.phone || "",
      city: p.city || "",
      district: p.district || "",
      state: p.state || "",
      pincode: p.pincode || "",
      billing_address: p.billing_address || "",
      preferred_locations: (p.preferred_locations || []).join(", "),
      preferred_language: p.preferred_language || "",
      purchase_volume_note: p.purchase_volume_note || "",
    });
    setCatsSel(p.preferred_categories || []);
    setDocs(p.documents || []);
  }, [p, user?.phone]);
  if (isLoading) return <Loading />;
  if (error || !p) return <ErrorBox error={error} />;
  const commercial = (f.buyer_type || "individual") !== "individual";
  const b = (k: string) => ({ value: f[k] ?? "", onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  const status = p.verification_status;
  const locked = status === "pending";
  const save = async (e?: FormEvent) => {
    e?.preventDefault();
    setBusy(true);
    setErr(null);
    setMsg("");
    try {
      const body = {
        buyer_type: f.buyer_type || "individual",
        business_name: commercial ? f.business_name || null : null,
        tax_id: commercial ? f.tax_id || null : null,
        business_registration_number: commercial ? f.business_registration_number || null : null,
        contact_phone: f.contact_phone || null,
        city: f.city || null,
        district: f.district || null,
        state: f.state || null,
        pincode: f.pincode || null,
        billing_address: f.billing_address || null,
        preferred_categories: catsSel,
        preferred_locations: (f.preferred_locations || "").split(",").map((x) => x.trim()).filter(Boolean),
        preferred_language: f.preferred_language || null,
        purchase_volume_note: f.purchase_volume_note || null,
        document_ids: commercial ? docs.map((d) => d.id) : [],
      };
      const r = await put<BuyerProfile>("/buyer/profile", body);
      qc.setQueryData(["buyer-profile"], r);
      qc.invalidateQueries({ queryKey: ["buyer-dashboard"] });
      qc.invalidateQueries({ queryKey: ["buyer-verif-history"] });
      setMsg(r.notice === "re_review" ? t("bw.savedReReview") : t("vw.saved"));
    } catch (x) {
      setErr(x);
    } finally {
      setBusy(false);
    }
  };
  const upload = async (file: File) => {
    if (!user) return;
    setUploading(true);
    setErr(null);
    try {
      const fd = new FormData();
      fd.append("entity_type", "user");
      fd.append("entity_id", String(user.id));
      fd.append("kind", "document");
      fd.append("file", file);
      const d = await api<{ id: number; original_filename: string; content_type: string }>("/documents", { method: "POST", body: fd });
      setDocs([...docs, { id: d.id, filename: d.original_filename, content_type: d.content_type, url: `/api/v1/documents/${d.id}/content` }]);
    } catch (x) {
      setErr(x);
    } finally {
      setUploading(false);
    }
  };
  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      const r = await post<BuyerProfile>("/buyer/verification/submit");
      qc.setQueryData(["buyer-profile"], r);
      qc.invalidateQueries({ queryKey: ["buyer-verif-history"] });
      qc.invalidateQueries({ queryKey: ["buyer-dashboard"] });
      setMsg(t("bw.submitted"));
      setConfirm(false);
    } catch (x) {
      setErr(x);
      setConfirm(false);
    } finally {
      setBusy(false);
    }
  };
  const canSubmit = p.is_commercial && ["not_submitted", "needs_info", "rejected"].includes(status);
  const dirty = p.exists && (f.buyer_type || "individual") !== p.buyer_type;
  return (
    <>
      <PageHeader title={t("bw.profileTitle")} subtitle={t("bw.profileSub")} actions={p.is_commercial ? <BuyerStatusBadge s={status} /> : undefined} />
      {p.is_commercial && (
        <Card className={`vw-status vw-status-${status}`}>
          <div className="vw-status-row">
            <span className="vw-status-icon" aria-hidden="true">
              <BadgeCheck size={20} />
            </span>
            <div>
              <strong>{t(`bw.status.${status}`)}</strong>
              <p className="small muted">{t(`bw.statusSub.${status}`)}</p>
              {p.status_note && (
                <p className="small">
                  <strong>{t("vw.reviewerNote")}:</strong> {p.status_note}
                </p>
              )}
              {canSubmit && p.missing_for_review && p.missing_for_review.length > 0 && (
                <p className="small">
                  {t("vw.missing")}: {p.missing_for_review.map((k) => t(`bw.req.${k}`)).join(", ")}
                </p>
              )}
            </div>
            {canSubmit && (
              <div className="vw-status-cta">
                <Button disabled={!!p.missing_for_review?.length || dirty} onClick={() => setConfirm(true)}>
                  {t("vw.submitReview")}
                </Button>
              </div>
            )}
          </div>
        </Card>
      )}
      {msg && <Notice tone="success">{msg}</Notice>}
      <ErrorBox error={err} />
      <form className="vw-form" onSubmit={save}>
        <Card title={t("bw.secType")} subtitle={t("bw.secTypeSub")}>
          <div className="bw-types" role="radiogroup" aria-label={t("bw.buyerType")}>
            {BUYER_TYPES.map((x) => (
              <label key={x} className={`bw-type ${(f.buyer_type || "individual") === x ? "is-on" : ""}`}>
                <input type="radio" name="buyer_type" value={x} checked={(f.buyer_type || "individual") === x} onChange={() => setF({ ...f, buyer_type: x })} disabled={locked && x !== f.buyer_type} />
                <strong>{t(`bw.type.${x}`)}</strong>
                <small>{t(`bw.typeHint.${x}`)}</small>
              </label>
            ))}
          </div>
          {p.exists && (p.buyer_type === "household" || p.buyer_type === "business") && <Notice>{t("bw.legacyType")}</Notice>}
          {locked && <Notice>{t("bw.lockedWhilePending")}</Notice>}
        </Card>

        {commercial && (
          <Card title={t("bw.secBusiness")} subtitle={t("bw.secBusinessSub")}>
            <div className="form-grid">
              <Field label={t("bw.businessName")} required {...b("business_name")} maxLength={150} disabled={locked} />
              <Field label={t("bw.gstin")} {...b("tax_id")} maxLength={15} hint={t("bw.gstinHint")} disabled={locked} autoCapitalize="characters" />
              <Field label={t("bw.regNo")} {...b("business_registration_number")} maxLength={60} hint={t("bw.regNoHint")} disabled={locked} />
              <TextArea label={t("bw.billingAddress")} {...b("billing_address")} maxLength={1000} />
            </div>
            <h3 className="bw-sub">{t("bw.documents")}</h3>
            <p className="small muted">{t("bw.documentsHint")}</p>
            <DocList docs={docs} onRemove={locked ? undefined : (id) => setDocs(docs.filter((d) => d.id !== id))} />
            {!locked && (
              <label className="btn btn-secondary btn-sm bw-upload">
                <Upload size={15} aria-hidden="true" /> {uploading ? t("common.loading") : t("bw.uploadDoc")}
                <input
                  type="file"
                  className="sr-only"
                  accept="application/pdf,image/*"
                  disabled={uploading || docs.length >= 10}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) upload(file);
                    e.target.value = "";
                  }}
                />
              </label>
            )}
            <p className="small muted">{t("bw.docsPrivate")}</p>
          </Card>
        )}

        <Card title={t("bw.secContact")} subtitle={t("bw.secContactSub")}>
          <div className="form-grid">
            <Field label={t("bw.phone")} type="tel" {...b("contact_phone")} maxLength={20} />
            <Field label={t("bw.city")} {...b("city")} maxLength={120} />
            <Field label={t("farm.district")} {...b("district")} maxLength={120} />
            <Field label={t("farm.state")} {...b("state")} maxLength={120} />
            <Field label={t("bw.pincode")} {...b("pincode")} inputMode="numeric" maxLength={10} />
            <Select label={t("bw.language")} {...b("preferred_language")} placeholder={t("common.any")} options={[{ value: "en", label: "English" }, { value: "te", label: "తెలుగు" }, { value: "hi", label: "हिंदी" }]} />
          </div>
        </Card>

        <Card title={t("bw.secPrefs")} subtitle={t("bw.secPrefsSub")}>
          <fieldset className="vw-chips">
            <legend>{t("bw.prefCategories")}</legend>
            {(tree || []).map((c) => {
              const on = catsSel.includes(c.code);
              return (
                <label key={c.code} className={`chip ${on ? "is-on" : ""}`}>
                  <input type="checkbox" checked={on} onChange={() => setCatsSel(on ? catsSel.filter((x) => x !== c.code) : [...catsSel, c.code])} />
                  {c.name}
                </label>
              );
            })}
          </fieldset>
          <div className="form-grid">
            <Field label={t("bw.prefLocations")} {...b("preferred_locations")} hint={t("vw.commaHint")} />
            <Field label={t("bw.volume")} {...b("purchase_volume_note")} maxLength={300} hint={t("bw.volumeHint")} />
          </div>
        </Card>
        <div className="vw-form-actions">
          <Button type="submit" size="lg" loading={busy}>
            {t("common.save")}
          </Button>
        </div>
      </form>

      <AddressBook />

      {p.is_commercial && history.length > 0 && (
        <Card title={t("vw.history")} subtitle={t("vw.historySub")}>
          <ol className="vw-timeline">
            {history.map((h) => (
              <li key={h.id}>
                <strong>{t(`bw.status.${h.to_status}`)}</strong> <small className="muted">{fmt.dateTime(h.created_at)}</small>
                {h.note && <p>{h.note}</p>}
              </li>
            ))}
          </ol>
        </Card>
      )}
      <Modal open={confirm} title={t("vw.submitTitle")} onClose={() => setConfirm(false)}>
        <p>{t("bw.submitBody")}</p>
        <div className="modal-actions">
          <Button variant="ghost" onClick={() => setConfirm(false)}>
            {t("common.cancel")}
          </Button>
          <Button loading={busy} onClick={submit}>
            {t("vw.submitReview")}
          </Button>
        </div>
      </Modal>
    </>
  );
}

interface Address {
  id: number;
  label: string;
  contact_name: string | null;
  contact_phone: string | null;
  line1: string;
  line2: string | null;
  city: string | null;
  district: string | null;
  state: string | null;
  pincode: string | null;
  instructions: string | null;
  is_default: boolean;
  formatted: string;
}

const EMPTY_ADDR = { label: "", contact_name: "", contact_phone: "", line1: "", line2: "", city: "", district: "", state: "", pincode: "", instructions: "", is_default: false };

function AddressBook() {
  const t = useT();
  const qc = useQueryClient();
  const { data: rows = [], isLoading } = useQuery({ queryKey: ["buyer-addresses"], queryFn: () => get<Address[]>("/buyer/addresses") });
  const [edit, setEdit] = useState<null | { id?: number; v: typeof EMPTY_ADDR }>(null);
  const [del0, setDel0] = useState<Address | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["buyer-addresses"] });
    qc.invalidateQueries({ queryKey: ["buyer-profile"] });
    qc.invalidateQueries({ queryKey: ["buyer-dashboard"] });
  };
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!edit) return;
    setBusy(true);
    setErr(null);
    const body = Object.fromEntries(Object.entries(edit.v).map(([k, v]) => [k, v === "" ? null : v]));
    try {
      if (edit.id) await patch(`/buyer/addresses/${edit.id}`, body);
      else await post("/buyer/addresses", body);
      refresh();
      setEdit(null);
    } catch (x) {
      setErr(x);
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    if (!del0) return;
    setBusy(true);
    try {
      await del(`/buyer/addresses/${del0.id}`);
      refresh();
      setDel0(null);
    } catch (x) {
      setErr(x);
    } finally {
      setBusy(false);
    }
  };
  const v = edit?.v || EMPTY_ADDR;
  const bind = (k: keyof typeof EMPTY_ADDR) => ({ value: String(v[k] ?? ""), onChange: (e: { target: { value: string } }) => edit && setEdit({ ...edit, v: { ...edit.v, [k]: e.target.value } }) });
  return (
    <Card title={t("bw.addresses")} subtitle={t("bw.addressesSub")} actions={<Button size="sm" variant="secondary" onClick={() => setEdit({ v: { ...EMPTY_ADDR } })}>{t("bw.addAddress")}</Button>}>
      {isLoading ? (
        <Loading />
      ) : !rows.length ? (
        <p className="muted">{t("bw.noAddresses")}</p>
      ) : (
        <ul className="bw-addresses">
          {rows.map((a) => (
            <li key={a.id}>
              <div>
                <strong>
                  <MapPin size={14} aria-hidden="true" /> {a.label}
                </strong>{" "}
                {a.is_default && <Badge tone="good">{t("bw.default")}</Badge>}
                <p className="small muted">{a.formatted}</p>
              </div>
              <div className="vw-actions">
                {!a.is_default && (
                  <Button size="sm" variant="ghost" onClick={async () => {
                    await patch(`/buyer/addresses/${a.id}`, { ...Object.fromEntries(Object.entries(a).filter(([k]) => k in EMPTY_ADDR)), is_default: true });
                    refresh();
                  }}>
                    {t("bw.makeDefault")}
                  </Button>
                )}
                <Button size="sm" variant="ghost" onClick={() => setEdit({ id: a.id, v: { ...EMPTY_ADDR, ...Object.fromEntries(Object.entries(a).filter(([k]) => k in EMPTY_ADDR).map(([k, x]) => [k, x ?? ""])) } as typeof EMPTY_ADDR })}>
                  {t("common.edit")}
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setDel0(a)}>
                  {t("common.remove")}
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}
      <Modal open={!!edit} title={edit?.id ? t("bw.editAddress") : t("bw.addAddress")} onClose={() => setEdit(null)}>
        <form className="form" onSubmit={save}>
          <ErrorBox error={err} />
          <div className="form-grid">
            <Field label={t("bw.addrLabel")} required maxLength={60} placeholder={t("bw.addrLabelPh")} {...bind("label")} />
            <Field label={t("bw.contactName")} maxLength={120} {...bind("contact_name")} />
            <Field label={t("bw.phone")} type="tel" maxLength={20} {...bind("contact_phone")} />
            <Field label={t("bw.line1")} required maxLength={250} {...bind("line1")} />
            <Field label={t("bw.line2")} maxLength={250} {...bind("line2")} />
            <Field label={t("bw.city")} maxLength={120} {...bind("city")} />
            <Field label={t("farm.district")} maxLength={120} {...bind("district")} />
            <Field label={t("farm.state")} maxLength={120} {...bind("state")} />
            <Field label={t("bw.pincode")} inputMode="numeric" maxLength={10} {...bind("pincode")} />
          </div>
          <Field label={t("bw.instructions")} maxLength={300} {...bind("instructions")} />
          <Check label={t("bw.useAsDefault")} checked={v.is_default} onChange={(e) => edit && setEdit({ ...edit, v: { ...edit.v, is_default: e.target.checked } })} />
          <div className="modal-actions">
            <Button type="button" variant="ghost" onClick={() => setEdit(null)}>
              {t("common.cancel")}
            </Button>
            <Button type="submit" loading={busy}>
              {t("common.save")}
            </Button>
          </div>
        </form>
      </Modal>
      <Modal open={!!del0} title={t("bw.removeAddressTitle")} onClose={() => setDel0(null)}>
        <p>{del0?.formatted}</p>
        <div className="modal-actions">
          <Button variant="ghost" onClick={() => setDel0(null)}>
            {t("common.cancel")}
          </Button>
          <Button loading={busy} onClick={remove}>
            {t("common.remove")}
          </Button>
        </div>
      </Modal>
    </Card>
  );
}

/* ------------------------------------------------------------------ saved */

type SavedTab = "products" | "suppliers" | "searches" | "recent";

interface SavedSearch {
  id: number;
  name: string;
  query: Record<string, string>;
  notify: boolean;
  last_notified_at: string | null;
  created_at: string;
}

export function SavedPage() {
  const t = useT();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as SavedTab) || "products";
  const toggleSave = useSaveListing();
  const { data: tree } = useCategories();
  const cats = useMemo(() => categoryIndex(tree), [tree]);
  const products = useQuery({ queryKey: ["saved-listings"], queryFn: () => get<Listing[]>("/buyer/saved/listings"), enabled: tab === "products" });
  const suppliers = useQuery({ queryKey: ["saved-suppliers"], queryFn: () => get<Supplier[]>("/buyer/saved/suppliers"), enabled: tab === "suppliers" });
  const searches = useQuery({ queryKey: ["saved-searches"], queryFn: () => get<SavedSearch[]>("/buyer/saved-searches"), enabled: tab === "searches" });
  const recent = useQuery({ queryKey: ["recently-viewed"], queryFn: () => get<Listing[]>("/buyer/recent?limit=30"), enabled: tab === "recent" });
  const [err, setErr] = useState<unknown>(null);
  const run = async (fn: () => Promise<unknown>, keys: string[][]) => {
    setErr(null);
    try {
      await fn();
      keys.forEach((k) => qc.invalidateQueries({ queryKey: k }));
    } catch (x) {
      setErr(x);
    }
  };
  const searchLink = (q: Record<string, string>) => `/market${qs(q)}`;
  const describe = (q: Record<string, string>) =>
    [q.q && `“${q.q}”`, q.category && (cats.get(q.category)?.name || q.category), q.subcategory && cats.get(q.subcategory)?.name, q.district, q.state, q.max_price && `≤ ₹${q.max_price}`, q.delivery && t("shop.delivery")].filter(Boolean).join(" · ");
  return (
    <>
      <PageHeader title={t("bw.savedTitle")} subtitle={t("bw.savedSub")} />
      <Tabs<SavedTab>
        value={tab}
        onChange={(v) => setParams({ tab: v })}
        tabs={[
          { id: "products", label: t("bw.tab.products") },
          { id: "suppliers", label: t("bw.tab.suppliers") },
          { id: "searches", label: t("bw.tab.searches") },
          { id: "recent", label: t("bw.tab.recent") },
        ]}
      />
      <ErrorBox error={err} />
      {tab === "products" &&
        (products.isLoading ? (
          <SkeletonCards n={3} />
        ) : !products.data?.length ? (
          <EmptyState icon="🔖" title={t("bw.noSavedProducts")} body={t("bw.noSavedProductsBody")} action={<LinkButton to="/market">{t("shop.browse")}</LinkButton>} />
        ) : (
          <div className="shop-grid">
            {products.data.map((l) => (
              <div key={l.id} className={l.available === false ? "bw-unavailable" : ""}>
                <ListingCard l={l} cats={cats} onToggleSave={toggleSave} />
                {l.available === false && <p className="small tone-bad">{t("shop.notAvailable")}</p>}
              </div>
            ))}
          </div>
        ))}
      {tab === "suppliers" &&
        (suppliers.isLoading ? (
          <Loading />
        ) : !suppliers.data?.length ? (
          <EmptyState icon="🏪" title={t("bw.noSavedSuppliers")} body={t("bw.noSavedSuppliersBody")} action={<LinkButton to="/market/suppliers">{t("shop.findSuppliers")}</LinkButton>} />
        ) : (
          <div className="bw-supplier-grid">
            {suppliers.data.map((s) => (
              <SupplierCard key={s.seller_id} s={s} cats={cats} onToggle={() => run(() => del(`/buyer/saved/suppliers/${s.seller_id}`), [["saved-suppliers"], ["suppliers"]])} />
            ))}
          </div>
        ))}
      {tab === "searches" && (
        <Card title={t("bw.searchesTitle")} subtitle={t("bw.searchesSub")}>
          {searches.isLoading ? (
            <Loading />
          ) : !searches.data?.length ? (
            <EmptyState icon="🔔" title={t("bw.noSearches")} body={t("bw.noSearchesBody")} action={<LinkButton to="/market">{t("shop.browse")}</LinkButton>} />
          ) : (
            <ul className="bw-searches">
              {searches.data.map((s) => (
                <li key={s.id}>
                  <div>
                    <Link to={searchLink(s.query)} className="vw-link">
                      <strong>{s.name}</strong>
                    </Link>
                    <p className="small muted">{describe(s.query)}</p>
                    {s.last_notified_at && <p className="small muted">{t("bw.lastAlert", { when: fmt.ago(s.last_notified_at) })}</p>}
                  </div>
                  <div className="vw-actions">
                    <Check label={t("bw.alertsOn")} checked={s.notify} onChange={(e) => run(() => patch(`/buyer/saved-searches/${s.id}`, { notify: e.target.checked }), [["saved-searches"], ["buyer-dashboard"]])} />
                    <Button size="sm" variant="ghost" onClick={() => run(() => del(`/buyer/saved-searches/${s.id}`), [["saved-searches"], ["buyer-dashboard"]])}>
                      {t("common.remove")}
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
          <p className="small muted">{t("shop.notifyHow")}</p>
        </Card>
      )}
      {tab === "recent" &&
        (recent.isLoading ? (
          <SkeletonCards n={3} />
        ) : !recent.data?.length ? (
          <EmptyState icon="👀" title={t("bw.noRecent")} action={<LinkButton to="/market">{t("shop.browse")}</LinkButton>} />
        ) : (
          <div className="shop-grid">
            {recent.data.map((l) => (
              <ListingCard key={l.id} l={l} cats={cats} onToggleSave={toggleSave} />
            ))}
          </div>
        ))}
    </>
  );
}

/* ------------------------------------------------------------------ suppliers */

function SupplierCard({ s, cats, onToggle }: { s: Supplier; cats: ReturnType<typeof categoryIndex>; onToggle?: () => void }) {
  const t = useT();
  return (
    <article className="bw-supplier">
      <Link to={`/market/suppliers/${s.seller_id}`} className="bw-supplier-link">
        <div className="bw-supplier-head">
          <span className="bw-avatar" aria-hidden="true">
            <Building2 size={18} />
          </span>
          <div>
            <h3>{s.business_name}</h3>
            <p className="small muted">
              {t(`bw.sellerType.${s.seller_type}`)} · {[s.district, s.state].filter(Boolean).join(", ") || t("vw.noLocation")}
            </p>
          </div>
        </div>
        {s.badges.length > 0 ? (
          <span className="shop-verified">
            <BadgeCheck size={14} aria-hidden="true" /> {t("shop.verifiedSeller")}
          </span>
        ) : (
          <span className="small muted">{t("market.notVerified")}</span>
        )}
        <p className="small">
          {s.rating.average ? <Stars value={s.rating.average} /> : <span className="muted">{t("shop.noReviewsYet")}</span>} · {t("market.completedOrders", { n: s.rating.completed_orders })}
        </p>
        <p className="small">
          <strong>{t("bw.activeListingsN", { n: s.active_listings })}</strong>
          {s.categories.length > 0 && <> · {s.categories.map((c) => cats.get(c)?.name || c).join(", ")}</>}
        </p>
        {s.delivers && (
          <p className="small muted">
            <Truck size={13} aria-hidden="true" /> {t("bw.offersDelivery")}
          </p>
        )}
      </Link>
      {onToggle && (
        <button type="button" className={`shop-save ${s.saved ? "is-on" : ""}`} aria-pressed={s.saved} aria-label={s.saved ? t("bw.unsaveSupplier") : t("bw.saveSupplier")} title={s.saved ? t("bw.unsaveSupplier") : t("bw.saveSupplier")} onClick={onToggle}>
          {s.saved ? <BookmarkCheck size={18} /> : <Bookmark size={18} />}
        </button>
      )}
    </article>
  );
}

export function SuppliersPage() {
  const t = useT();
  const qc = useQueryClient();
  const canBuy = useCanBuy();
  const { data: tree } = useCategories();
  const cats = useMemo(() => categoryIndex(tree), [tree]);
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") || "");
  const filters: Record<string, string> = {};
  ["q", "category", "state", "district", "verified", "delivery", "seller_type"].forEach((k) => {
    const v = params.get(k);
    if (v) filters[k] = v;
  });
  const [limit, setLimit] = useState(24);
  const { data, isLoading, error } = useQuery({ queryKey: ["suppliers", filters, limit], queryFn: () => get<{ items: Supplier[]; total: number; has_more: boolean }>(`/market/suppliers${qs({ ...filters, limit })}`) });
  const set = (k: string, v: string | null) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    setParams(next);
    setLimit(24);
  };
  const toggle = async (s: Supplier) => {
    if (s.saved) await del(`/buyer/saved/suppliers/${s.seller_id}`);
    else await put(`/buyer/saved/suppliers/${s.seller_id}`, {});
    qc.invalidateQueries({ queryKey: ["suppliers"] });
    qc.invalidateQueries({ queryKey: ["saved-suppliers"] });
  };
  const any = Object.keys(filters).length > 0;
  return (
    <>
      <PageHeader title={t("shop.findSuppliers")} subtitle={t("bw.suppliersSub")} />
      <form
        className="vw-search"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          set("q", q.trim() || null);
        }}
      >
        <Field label={t("bw.supplierSearch")} value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("bw.supplierSearchPh")} />
        <Button type="submit">{t("vw.search")}</Button>
      </form>
      <div className="bw-filter-row">
        <Select label={t("shop.categories")} value={filters.category || ""} placeholder={t("common.all")} onChange={(e) => set("category", e.target.value || null)} options={(tree || []).map((c) => ({ value: c.code, label: c.name }))} />
        <Select label={t("bw.sellerKind")} value={filters.seller_type || ""} placeholder={t("common.all")} onChange={(e) => set("seller_type", e.target.value || null)} options={["farmer", "supplier", "trader", "company"].map((x) => ({ value: x, label: t(`bw.sellerType.${x}`) }))} />
        <Field label={t("farm.state")} defaultValue={filters.state || ""} onBlur={(e) => set("state", e.target.value.trim() || null)} />
        <Field label={t("farm.district")} defaultValue={filters.district || ""} onBlur={(e) => set("district", e.target.value.trim() || null)} />
        <div className="bw-flags">
          <Check label={t("shop.verifiedOnly")} checked={filters.verified === "true"} onChange={(e) => set("verified", e.target.checked ? "true" : null)} />
          <Check label={t("shop.deliveryAvailable")} checked={filters.delivery === "true"} onChange={(e) => set("delivery", e.target.checked ? "true" : null)} />
        </div>
      </div>
      <p className="small muted">{t("bw.supplierPrivacy")}</p>
      <ErrorBox error={error} />
      {isLoading ? (
        <Loading />
      ) : !data?.items.length ? (
        <EmptyState icon="🏪" title={any ? t("bw.noSuppliersMatch") : t("bw.noSuppliers")} body={any ? t("shop.noMatchesBody") : t("bw.noSuppliersBody")} action={any ? <Button variant="secondary" onClick={() => setParams(new URLSearchParams())}>{t("shop.clearAll")}</Button> : undefined} />
      ) : (
        <>
          <p className="shop-count">{t("bw.suppliersCount", { n: data.total })}</p>
          <div className="bw-supplier-grid">
            {data.items.map((s) => (
              <SupplierCard key={s.seller_id} s={s} cats={cats} onToggle={canBuy ? () => toggle(s) : undefined} />
            ))}
          </div>
          {data.has_more && (
            <div className="shop-more">
              <Button variant="secondary" onClick={() => setLimit(limit + 24)}>
                {t("shop.loadMore")}
              </Button>
            </div>
          )}
        </>
      )}
    </>
  );
}

export function SupplierPage() {
  const t = useT();
  const { id } = useParams();
  const qc = useQueryClient();
  const canBuy = useCanBuy();
  const toggleSave = useSaveListing();
  const { data: tree } = useCategories();
  const cats = useMemo(() => categoryIndex(tree), [tree]);
  const { data: s, isLoading, error } = useQuery({
    queryKey: ["supplier", id],
    queryFn: () => get<Supplier & { listings: Listing[]; member_since: string; reviews: { id: number; overall: number; product_quality: number; delivery: number; comment: string | null; seller_response: string | null; created_at: string }[] }>(`/market/suppliers/${id}`),
  });
  if (isLoading) return <Loading />;
  if (error || !s) return <ErrorBox error={error} />;
  const toggle = async () => {
    if (s.saved) await del(`/buyer/saved/suppliers/${s.seller_id}`);
    else await put(`/buyer/saved/suppliers/${s.seller_id}`, {});
    qc.invalidateQueries({ queryKey: ["supplier", id] });
    qc.invalidateQueries({ queryKey: ["saved-suppliers"] });
  };
  return (
    <>
      <nav className="crumbs" aria-label={t("shop.breadcrumb")}>
        <Link to="/market/suppliers">{t("shop.findSuppliers")}</Link>
      </nav>
      <PageHeader
        title={s.business_name}
        subtitle={`${t(`bw.sellerType.${s.seller_type}`)} · ${[s.district, s.state].filter(Boolean).join(", ") || t("vw.noLocation")}`}
        actions={
          canBuy ? (
            <Button variant="secondary" onClick={toggle} aria-pressed={s.saved}>
              {s.saved ? <BookmarkCheck size={16} aria-hidden="true" /> : <Bookmark size={16} aria-hidden="true" />} {s.saved ? t("bw.savedSupplier") : t("bw.saveSupplier")}
            </Button>
          ) : undefined
        }
      />
      <div className="grid-2">
        <Card title={t("bw.aboutSupplier")}>
          {s.description ? <p>{s.description}</p> : <p className="muted">{t("bw.noDescription")}</p>}
          <dl className="vw-dl vw-dl-wide">
            <div>
              <dt>{t("bw.verification")}</dt>
              <dd>{s.badges.length ? s.badges.map((b) => t(`verif.${b}`)).join(", ") : t("market.notVerified")}</dd>
            </div>
            <div>
              <dt>{t("bw.ratings")}</dt>
              <dd>{s.rating.average ? <Stars value={s.rating.average} /> : t("shop.noReviewsYet")}</dd>
            </div>
            <div>
              <dt>{t("bw.completedSales")}</dt>
              <dd>{fmt.int(s.rating.completed_orders)}</dd>
            </div>
            <div>
              <dt>{t("bw.onOveloSince")}</dt>
              <dd>{fmt.date(s.member_since)}</dd>
            </div>
            <div>
              <dt>{t("market.fulfillment")}</dt>
              <dd>{s.delivers ? t("bw.offersDelivery") : t("bw.pickupOnly")}</dd>
            </div>
          </dl>
          <p className="small muted">{t("bw.badgeMeaning")}</p>
        </Card>
        <Card title={t("bw.reviews")} subtitle={t("bw.reviewsSub")}>
          {s.reviews.length ? (
            s.reviews.slice(0, 6).map((r) => (
              <blockquote key={r.id} className="shop-review">
                <Stars value={r.overall} /> <small className="muted">{fmt.date(r.created_at)}</small>
                {r.comment && <p>{r.comment}</p>}
                {r.seller_response && <p className="small muted">↳ {r.seller_response}</p>}
              </blockquote>
            ))
          ) : (
            <p className="muted">{t("bw.noReviews")}</p>
          )}
        </Card>
      </div>
      <Section title={t("bw.productsFrom", { n: s.listings.length })}>
        {s.listings.length ? (
          <div className="shop-grid">
            {s.listings.map((l) => (
              <ListingCard key={l.id} l={l} cats={cats} onToggleSave={canBuy ? toggleSave : undefined} />
            ))}
          </div>
        ) : (
          <EmptyState icon="📦" title={t("bw.noActiveListings")} body={canBuy ? t("bw.saveToHear") : undefined} />
        )}
      </Section>
    </>
  );
}

