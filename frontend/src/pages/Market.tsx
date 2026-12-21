import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge, Button, Card, Check, EmptyState, ErrorBox, Field, LinkButton, Loading, Modal, Notice, PageHeader, Select, Stat, StatusBadge, Table, Tabs, TextArea, clean } from "../components/ui";
import { Icon } from "../components/Icon";
import { useEnumLabel, useT } from "../i18n";
import { get, newId, patch, post, put } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useMeta } from "../lib/farm";
import { fmt } from "../lib/format";
import type { Listing, Order, Payment } from "../lib/types";

export function Stars({ value }: { value: string | number | null | undefined }) {
  if (value === null || value === undefined) return null;
  const v = Number(value);
  return (
    <span className="stars" aria-label={`${v.toFixed(1)} / 5`}>
      {"★".repeat(Math.round(v))}
      {"☆".repeat(5 - Math.round(v))} <small>{v.toFixed(1)}</small>
    </span>
  );
}

function Badges({ badges }: { badges: string[] }) {
  const t = useT();
  if (!badges.length) return <small className="muted">{t("market.notVerified")}</small>;
  return (
    <span className="badge-row">
      {badges.map((b) => (
        <Badge key={b} tone="good">
          <Icon e="✓" /> {t(`verif.${b}`)}
        </Badge>
      ))}
    </span>
  );
}

/* ------------------------------------------------------------------ orders */

export function OrdersPage() {
  const t = useT();
  const [params, setParams] = useSearchParams();
  const role = (params.get("role") as "buyer" | "seller") || "buyer";
  const { hasRole } = useAuth();
  const nav = useNavigate();
  const { data = [], isLoading, error } = useQuery({ queryKey: ["orders", role], queryFn: () => get<Order[]>(`/orders?role=${role}`) });
  const tabs: { id: "buyer" | "seller"; label: string }[] = [];
  if (hasRole("buyer") || !hasRole("seller")) tabs.push({ id: "buyer", label: t("orders.purchases") });
  if (hasRole("seller")) tabs.push({ id: "seller", label: t("orders.sales") });
  return (
    <>
      <PageHeader title={role === "seller" ? t("nav.salesOrders") : t("nav.myOrders")} />
      {tabs.length > 1 && <Tabs value={role} onChange={(v) => setParams({ role: v })} tabs={tabs} />}
      <ErrorBox error={error} />
      {isLoading ? (
        <Loading />
      ) : (
        <Table
          rows={data}
          rowKey={(o) => o.id}
          onRowClick={(o) => nav(`/orders/${o.id}`)}
          empty={<EmptyState icon="📃" title={t("empty.orders")} action={role === "buyer" ? <LinkButton to="/market">{t("nav.market")}</LinkButton> : undefined} />}
          columns={[
            { key: "order_number", label: t("orders.number") },
            { key: "created_at", label: t("common.date"), render: (o) => fmt.date(o.created_at) },
            { key: "counterparty_name", label: role === "seller" ? t("orders.buyer") : t("orders.seller") },
            { key: "items", label: t("market.product"), render: (o) => o.items.map((i) => i.product_name).join(", ") },
            { key: "total", label: t("orders.total"), align: "right", render: (o) => fmt.money(o.total) },
            { key: "status", label: t("common.status"), render: (o) => <StatusBadge s={o.status} /> },
            { key: "payment_status", label: t("orders.payment"), render: (o) => <StatusBadge s={o.payment_status} /> },
          ]}
        />
      )}
    </>
  );
}

export function OrderPage() {
  const t = useT();
  const label = useEnumLabel();
  const { id } = useParams();
  const qc = useQueryClient();
  const { data: o, isLoading, error, refetch } = useQuery({ queryKey: ["order", id], queryFn: () => get<Order>(`/orders/${id}`) });
  const [err, setErr] = useState<unknown>(null);
  const [reasonFor, setReasonFor] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [ref, setRef] = useState("");
  const [payKey] = useState(() => newId());
  const [review, setReview] = useState({ product_quality: 5, communication: 5, accuracy: 5, delivery: 5, overall: 5, comment: "" });
  const [dispute, setDispute] = useState<{ reason: string; description: string } | null>(null);
  if (isLoading) return <Loading />;
  if (error || !o) return <ErrorBox error={error} />;
  const run = async (fn: () => Promise<unknown>) => {
    setErr(null);
    try {
      await fn();
      await refetch();
      qc.invalidateQueries({ queryKey: ["orders"] });
    } catch (e) {
      setErr(e);
    }
  };
  const move = (status: string, why?: string) => run(() => post(`/orders/${o.id}/status`, { status, reason: why || null }));
  const needsReason = ["REJECTED", "CANCELLED", "FAILED", "DISPUTED"];
  const startPayment = (provider: string) => run(() => post<Payment>(`/orders/${o.id}/payments`, { provider, method: provider === "manual" ? (o.fulfillment === "delivery" ? "cash_on_delivery" : "pay_at_pickup") : "upi" }, { "Idempotency-Key": payKey }));
  const pay = o.payment;
  return (
    <>
      <PageHeader
        title={`${t("orders.order")} ${o.order_number}`}
        subtitle={
          <>
            {o.my_role === "seller" ? t("orders.buyer") : t("orders.seller")}: {o.counterparty_name} · {fmt.dateTime(o.created_at)}
          </>
        }
      />
      <ErrorBox error={err} />
      <div className="status-track" aria-label={t("orders.progress")}>
        {["PLACED", "ACCEPTED", "PREPARING", "READY", ...(o.fulfillment === "delivery" ? ["OUT_FOR_DELIVERY"] : []), "DELIVERED", "COMPLETED"].map((s) => {
          const reached = o.history.some((h) => h.to === s);
          return (
            <span key={s} className={`track-step ${reached ? "done" : ""} ${o.status === s ? "current" : ""}`}>
              {label(s)}
            </span>
          );
        })}
      </div>
      <p>
        <StatusBadge s={o.status} /> <StatusBadge s={o.payment_status} /> <span className="muted">{label(o.delivery_status)}</span>
      </p>
      <div className="grid-2">
        <Card title={t("orders.items")}>
          <Table
            rows={o.items}
            rowKey={(i) => i.id}
            columns={[
              { key: "product_name", label: t("market.product") },
              { key: "quantity", label: t("inventory.quantity"), align: "right", render: (i) => `${fmt.num(i.quantity, 3)} ${i.unit}` },
              { key: "unit_price", label: t("market.price"), align: "right", render: (i) => fmt.money(i.unit_price) },
              { key: "line_total", label: t("market.lineTotal"), align: "right", render: (i) => fmt.money(i.line_total) },
            ]}
          />
          <dl className="kv">
            <dt>{t("orders.subtotal")}</dt>
            <dd>{fmt.money(o.subtotal)}</dd>
            <dt>{t("orders.deliveryFee")}</dt>
            <dd>{fmt.money(o.delivery_fee)}</dd>
            <dt>
              <strong>{t("orders.total")}</strong>
            </dt>
            <dd>
              <strong>{fmt.money(o.total)}</strong>
            </dd>
            <dt>{t("market.fulfillment")}</dt>
            <dd>
              {label(o.fulfillment)} {o.delivery_address && `· ${o.delivery_address}`}
            </dd>
            {o.buyer_note && (
              <>
                <dt>{t("market.note")}</dt>
                <dd>{o.buyer_note}</dd>
              </>
            )}
          </dl>
        </Card>
        <Card title={t("orders.actions")}>
          {o.allowed_actions.length === 0 ? (
            <p className="muted">{t("orders.noActions")}</p>
          ) : (
            <div className="btn-row">
              {o.allowed_actions.map((a) => (
                <Button key={a} variant={["REJECTED", "CANCELLED", "FAILED", "DISPUTED"].includes(a) ? "ghost" : a === "COMPLETED" ? "success" : "primary"} onClick={() => (needsReason.includes(a) ? (a === "DISPUTED" ? setDispute({ reason: "quality", description: "" }) : setReasonFor(a)) : move(a))}>
                  {t(`orders.to.${a}`)}
                </Button>
              ))}
            </div>
          )}
          {o.my_role === "buyer" && o.status === "DELIVERED" && o.payment_status !== "paid" && <Notice tone="warn">{t("orders.payBeforeComplete")}</Notice>}
          <h3>{t("orders.payment")}</h3>
          <Notice>{t("market.noWallet")}</Notice>
          {!pay ? (
            o.my_role === "buyer" && !["REJECTED", "CANCELLED", "FAILED", "REFUNDED"].includes(o.status) ? (
              <div className="btn-row">
                <Button onClick={() => startPayment("manual")}>{o.fulfillment === "delivery" ? t("pay.cod") : t("pay.atPickup")}</Button>
                <Button variant="secondary" onClick={() => startPayment("sandbox")}>{t("pay.sandbox")}</Button>
              </div>
            ) : (
              <p className="muted">{t("pay.none")}</p>
            )
          ) : (
            <dl className="kv">
              <dt>{t("pay.provider")}</dt>
              <dd>{label(pay.provider)}</dd>
              <dt>{t("pay.reference")}</dt>
              <dd>
                <code>{pay.provider_reference}</code>
              </dd>
              <dt>{t("common.status")}</dt>
              <dd>
                <StatusBadge s={pay.status} />
              </dd>
              <dt>{t("fin.amount")}</dt>
              <dd>{fmt.money(pay.amount)}</dd>
            </dl>
          )}
          {pay && pay.provider === "sandbox" && o.my_role === "buyer" && pay.status !== "succeeded" && (
            <div className="btn-row">
              <Notice tone="warn">{t("pay.sandboxNote")}</Notice>
              <Button variant="success" onClick={() => run(() => post("/payments/sandbox/simulate", { provider_reference: pay.provider_reference, outcome: "succeeded" }))}>{t("pay.simulateSuccess")}</Button>
              <Button variant="ghost" onClick={() => run(() => post("/payments/sandbox/simulate", { provider_reference: pay.provider_reference, outcome: "failed" }))}>{t("pay.simulateFail")}</Button>
            </div>
          )}
          {pay && pay.provider === "manual" && o.my_role === "seller" && pay.status !== "succeeded" && (
            <form
              className="inline-form"
              onSubmit={(e) => {
                e.preventDefault();
                run(() => post(`/orders/${o.id}/payments/${pay.id}/confirm-received`, { external_reference: ref }));
              }}
            >
              <Field label={t("pay.receivedRef")} required minLength={3} value={ref} onChange={(e) => setRef(e.target.value)} hint={t("pay.receivedHint")} />
              <Button type="submit">{t("pay.confirmReceived")}</Button>
            </form>
          )}
        </Card>
      </div>
      {o.my_role === "buyer" && o.status === "COMPLETED" && !o.reviewed && (
        <Card title={t("review.title")}>
          <form
            className="form"
            onSubmit={(e) => {
              e.preventDefault();
              run(() => post(`/orders/${o.id}/review`, { ...review, comment: review.comment || null }));
            }}
          >
            <div className="form-grid">
              {(["product_quality", "communication", "accuracy", "delivery", "overall"] as const).map((k) => (
                <Select key={k} label={t(`review.${k}`)} value={String(review[k])} onChange={(e) => setReview({ ...review, [k]: Number(e.target.value) })} options={[5, 4, 3, 2, 1].map((n) => ({ value: n, label: "★".repeat(n) }))} />
              ))}
            </div>
            <TextArea label={t("review.comment")} value={review.comment} onChange={(e) => setReview({ ...review, comment: e.target.value })} />
            <Button type="submit">{t("review.submit")}</Button>
          </form>
        </Card>
      )}
      <Card title={t("orders.history")}>
        <ol className="timeline">
          {o.history.map((h, i) => (
            <li key={i}>
              <strong>{label(h.to)}</strong> <small className="muted">{fmt.dateTime(h.at)}</small>
              {h.reason && <p className="small">{h.reason}</p>}
            </li>
          ))}
        </ol>
      </Card>
      <Modal open={!!reasonFor} onClose={() => setReasonFor(null)} title={reasonFor ? t(`orders.to.${reasonFor}`) : ""}>
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault();
            if (reasonFor) move(reasonFor, reason).then(() => setReasonFor(null));
          }}
        >
          <TextArea label={t("orders.reason")} required value={reason} onChange={(e) => setReason(e.target.value)} />
          <Button type="submit" variant="danger">{t("common.confirm")}</Button>
        </form>
      </Modal>
      <Modal open={!!dispute} onClose={() => setDispute(null)} title={t("dispute.title")}>
        {dispute && (
          <form
            className="form"
            onSubmit={(e) => {
              e.preventDefault();
              run(() => post(`/orders/${o.id}/disputes`, dispute)).then(() => setDispute(null));
            }}
          >
            <Select label={t("dispute.reason")} value={dispute.reason} onChange={(e) => setDispute({ ...dispute, reason: e.target.value })} options={["not_received", "quality", "quantity", "wrong_item", "payment", "other"].map((r) => ({ value: r, label: t(`dispute.r.${r}`) }))} />
            <TextArea label={t("common.description")} required minLength={10} value={dispute.description} onChange={(e) => setDispute({ ...dispute, description: e.target.value })} />
            <p className="muted small">{t("dispute.note")}</p>
            <Button type="submit" variant="danger">{t("dispute.submit")}</Button>
          </form>
        )}
      </Modal>
    </>
  );
}

/* ------------------------------------------------------------------ seller tools */

interface Product {
  id: number;
  name: string;
  category: string;
  unit: string;
  description: string | null;
  is_active: boolean;
}

export function SellerPage() {
  const t = useT();
  const label = useEnumLabel();
  const qc = useQueryClient();
  const { data: meta } = useMeta();
  const [tab, setTab] = useState<"overview" | "listings" | "products" | "reviews" | "transactions" | "profile">("overview");
  const profile = useQuery({ queryKey: ["seller-profile"], queryFn: () => get<{ business_name: string; seller_type: string; description: string | null; district: string | null; state: string | null; pincode: string | null } | null>("/marketplace/seller-profile") });
  const summary = useQuery({ queryKey: ["seller-summary"], queryFn: () => get<{ orders_by_status: Record<string, number>; completed_sales: string; active_listings: number; rating: { average: string | null; reviews: number; completed_orders: number }; badges: string[] }>("/marketplace/seller/summary"), enabled: !!profile.data });
  const products = useQuery({ queryKey: ["products"], queryFn: () => get<Product[]>("/marketplace/products"), enabled: !!profile.data });
  const listings = useQuery({ queryKey: ["my-listings"], queryFn: () => get<Listing[]>("/marketplace/listings/mine"), enabled: !!profile.data });
  const reviews = useQuery({ queryKey: ["reviews-received"], queryFn: () => get<{ id: number; order_id: number; overall: number; comment: string | null; status: string; seller_response: string | null; created_at: string }[]>("/reviews/received"), enabled: tab === "reviews" });
  const tx = useQuery({ queryKey: ["transactions", "seller"], queryFn: () => get<{ total_value: string; items: { transaction_ref: string; order_id: number; product_name: string; quantity: string; unit: string; line_total: string; payment_status: string; completed_at: string }[] }>("/transactions?role=seller"), enabled: tab === "transactions" });
  const [modal, setModal] = useState<null | "product" | "listing">(null);
  const [editListing, setEditListing] = useState<Listing | null>(null);
  const [p, setP] = useState({ name: "", category: "eggs", unit: "tray", description: "" });
  const [l, setL] = useState<Record<string, string | boolean>>({ audience: "both", allows_pickup: true, allows_delivery: false, delivery_fee: "0", min_order_qty: "1", status: "active" });
  const [err, setErr] = useState<unknown>(null);
  const [resp, setResp] = useState<Record<number, string>>({});
  const [params, setParams] = useSearchParams();
  const fromBatch = params.get("from_batch");
  // "List birds for sale" from the dashboard: open the listing form prefilled from the batch (seller still reviews it)
  useEffect(() => {
    if (!fromBatch || !profile.data || !products.data) return;
    const qty = params.get("qty") || "";
    const age = params.get("age");
    const weight = params.get("weight");
    const birdProduct = products.data.find((x) => x.category === "live_birds");
    const details = [age ? t("sale.descAge", { n: age }) : "", weight ? t("sale.descWeight", { w: Number(weight).toFixed(2) }) : ""].filter(Boolean).join(" · ");
    setL((prev) => ({
      ...prev,
      title: params.get("title") || "",
      quantity_available: qty,
      district: params.get("district") || "",
      state: params.get("state") || "",
      description: details,
      ...(birdProduct ? { product_id: String(birdProduct.id) } : {}),
    }));
    if (!birdProduct) setP({ name: t("sale.productName"), category: "live_birds", unit: "bird", description: "" });
    setErr(null);
    setModal(birdProduct ? "listing" : "product");
    setParams({}, { replace: true });
  }, [fromBatch, profile.data, products.data]); // eslint-disable-line react-hooks/exhaustive-deps
  const run = async (fn: () => Promise<unknown>, after?: () => void) => {
    setErr(null);
    try {
      await fn();
      qc.invalidateQueries({ predicate: (q) => ["products", "my-listings", "seller-summary", "seller-profile", "reviews-received", "listings"].includes(String(q.queryKey[0])) });
      after?.();
    } catch (e) {
      setErr(e);
    }
  };
  if (profile.isLoading) return <Loading />;
  if (!profile.data) return <SellerProfileForm initial={null} onSaved={() => profile.refetch()} />;
  const s = summary.data;
  return (
    <>
      <PageHeader
        title={profile.data.business_name}
        subtitle={t("seller.subtitle")}
        actions={
          <>
            <Button onClick={() => { setErr(null); setModal(products.data?.length ? "listing" : "product"); }}><Icon e="➕" /> {t("seller.newListing")}</Button>
            <LinkButton to="/orders?role=seller" variant="secondary">{t("nav.salesOrders")}</LinkButton>
          </>
        }
      />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "overview", label: t("seller.overview") }, { id: "listings", label: t("seller.listings") }, { id: "products", label: t("seller.products") }, { id: "reviews", label: t("seller.reviews") }, { id: "transactions", label: t("seller.transactions") }, { id: "profile", label: t("seller.profile") }]} />
      <ErrorBox error={err} />
      {tab === "overview" && s && (
        <>
          <div className="stats">
            <Stat label={t("seller.activeListings")} value={fmt.int(s.active_listings)} />
            <Stat label={t("seller.completedSales")} value={fmt.money0(s.completed_sales)} />
            <Stat label={t("seller.newOrders")} value={fmt.int(s.orders_by_status.PLACED || 0)} to="/orders?role=seller" tone={s.orders_by_status.PLACED ? "warn" : undefined} />
            <Stat label={t("seller.inProgress")} value={fmt.int((s.orders_by_status.ACCEPTED || 0) + (s.orders_by_status.PREPARING || 0) + (s.orders_by_status.READY || 0) + (s.orders_by_status.OUT_FOR_DELIVERY || 0))} />
            <Stat label={t("seller.rating")} value={s.rating.average ? <Stars value={s.rating.average} /> : "—"} hint={t("market.reviewsCount", { n: s.rating.reviews })} />
          </div>
          <Card title={t("seller.trust")}>
            <Badges badges={s.badges} />
            <p className="muted small">{t("seller.trustHint")}</p>
            <LinkButton to="/profile" variant="ghost">{t("profile.requestVerification")}</LinkButton>
          </Card>
        </>
      )}
      {tab === "listings" && (
        <Table
          rows={listings.data || []}
          rowKey={(x) => x.id}
          onRowClick={setEditListing}
          empty={<EmptyState icon="🏷️" title={t("empty.myListings")} action={<Button onClick={() => setModal(products.data?.length ? "listing" : "product")}>{t("seller.newListing")}</Button>} />}
          columns={[
            { key: "title", label: t("market.product") },
            { key: "price", label: t("market.price"), align: "right", render: (x) => `${fmt.money(x.price_per_unit)} / ${x.unit}` },
            { key: "quantity_available", label: t("market.available"), align: "right", render: (x) => fmt.num(x.quantity_available, 2) },
            { key: "status", label: t("common.status"), render: (x) => <>{<StatusBadge s={x.status} />}{x.moderation_note && <small className="muted"> {x.moderation_note}</small>}</> },
          ]}
        />
      )}
      {tab === "products" && (
        <Card actions={<Button onClick={() => setModal("product")}><Icon e="➕" /> {t("seller.addProduct")}</Button>}>
          <Table
            rows={products.data || []}
            rowKey={(x) => x.id}
            empty={<EmptyState icon="📦" title={t("empty.products")} />}
            columns={[
              { key: "name", label: t("market.product") },
              { key: "category", label: t("task.category"), render: (x) => label(x.category) },
              { key: "unit", label: t("inventory.unit") },
            ]}
          />
        </Card>
      )}
      {tab === "reviews" && (
        <Table
          rows={reviews.data || []}
          rowKey={(r) => r.id}
          empty={<EmptyState icon="⭐" title={t("empty.reviews")} />}
          columns={[
            { key: "created_at", label: t("common.date"), render: (r) => fmt.date(r.created_at) },
            { key: "overall", label: t("review.overall"), render: (r) => <Stars value={r.overall} /> },
            { key: "comment", label: t("review.comment"), render: (r) => r.comment || "—" },
            {
              key: "resp",
              label: t("review.response"),
              render: (r) =>
                r.seller_response || (
                  <form className="inline-form" onSubmit={(e) => { e.preventDefault(); run(() => post(`/reviews/${r.id}/response`, { response: resp[r.id] })); }}>
                    <input aria-label={t("review.response")} value={resp[r.id] || ""} onChange={(e) => setResp({ ...resp, [r.id]: e.target.value })} />
                    <Button size="sm" type="submit" disabled={!resp[r.id]}>{t("review.reply")}</Button>
                  </form>
                ),
            },
          ]}
        />
      )}
      {tab === "transactions" && (
        <Card title={t("seller.ledger")}>
          <p>
            {t("seller.ledgerTotal")}: <strong>{fmt.money(tx.data?.total_value)}</strong>
          </p>
          <Table
            rows={tx.data?.items || []}
            rowKey={(x) => `${x.transaction_ref}-${x.product_name}`}
            empty={<EmptyState icon="📒" title={t("empty.transactions")} />}
            columns={[
              { key: "transaction_ref", label: t("seller.txRef") },
              { key: "completed_at", label: t("common.date"), render: (x) => fmt.date(x.completed_at) },
              { key: "product_name", label: t("market.product") },
              { key: "qty", label: t("inventory.quantity"), align: "right", render: (x) => `${fmt.num(x.quantity, 3)} ${x.unit}` },
              { key: "line_total", label: t("market.lineTotal"), align: "right", render: (x) => fmt.money(x.line_total) },
              { key: "payment_status", label: t("orders.payment"), render: (x) => <StatusBadge s={x.payment_status} /> },
            ]}
          />
        </Card>
      )}
      {tab === "profile" && <SellerProfileForm initial={profile.data} onSaved={() => profile.refetch()} />}
      <Modal open={modal === "product"} onClose={() => setModal(null)} title={t("seller.addProduct")}>
        <form className="form" onSubmit={(e) => { e.preventDefault(); run(async () => {
              const created = await post<Product>("/marketplace/products", clean(p));
              setL((prev) => ({ ...prev, product_id: String(created.id) }));
            }, () => setModal("listing")); }}>
          <Field label={t("market.product")} required value={p.name} onChange={(e) => setP({ ...p, name: e.target.value })} />
          <Select label={t("task.category")} value={p.category} onChange={(e) => setP({ ...p, category: e.target.value })} options={(meta?.product_categories || []).map((c) => ({ value: c, label: label(c) }))} />
          <Select label={t("inventory.unit")} value={p.unit} onChange={(e) => setP({ ...p, unit: e.target.value })} options={(meta?.units || []).map((u) => ({ value: u, label: u }))} />
          <TextArea label={t("common.description")} value={p.description} onChange={(e) => setP({ ...p, description: e.target.value })} />
          <ErrorBox error={err} />
          <Button type="submit" size="lg">{t("common.next")}</Button>
        </form>
      </Modal>
      <Modal open={modal === "listing"} onClose={() => setModal(null)} title={t("seller.newListing")} wide>
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault();
            run(() => post("/marketplace/listings", clean({ ...l, product_id: Number(l.product_id) })), () => { setModal(null); setTab("listings"); });
          }}
        >
          <div className="form-grid">
            <Select label={t("market.product")} required value={String(l.product_id || "")} onChange={(e) => setL({ ...l, product_id: e.target.value })} placeholder={t("common.choose")} options={(products.data || []).map((x) => ({ value: x.id, label: `${x.name} (${x.unit})` }))} />
            <Field label={t("seller.listingTitle")} required value={String(l.title || "")} onChange={(e) => setL({ ...l, title: e.target.value })} />
            <Field label={t("seller.pricePerUnit")} type="number" step="0.01" min="0.01" required value={String(l.price_per_unit || "")} onChange={(e) => setL({ ...l, price_per_unit: e.target.value })} />
            <Field label={t("seller.quantity")} type="number" step="0.001" min="0" required value={String(l.quantity_available || "")} onChange={(e) => setL({ ...l, quantity_available: e.target.value })} />
            <Field label={t("market.minOrder")} type="number" step="0.001" min="0.001" value={String(l.min_order_qty)} onChange={(e) => setL({ ...l, min_order_qty: e.target.value })} />
            <Select label={t("market.forBuyers")} value={String(l.audience)} onChange={(e) => setL({ ...l, audience: e.target.value })} options={["both", "household", "business"].map((a) => ({ value: a, label: t(`market.audience.${a}`) }))} />
            <Field label={t("farm.district")} value={String(l.district || "")} onChange={(e) => setL({ ...l, district: e.target.value })} />
            <Field label={t("farm.state")} value={String(l.state || "")} onChange={(e) => setL({ ...l, state: e.target.value })} />
          </div>
          <Check label={t("market.pickup")} checked={!!l.allows_pickup} onChange={(e) => setL({ ...l, allows_pickup: e.target.checked })} />
          <Check label={t("market.deliveryAvailable")} checked={!!l.allows_delivery} onChange={(e) => setL({ ...l, allows_delivery: e.target.checked })} />
          {l.allows_delivery && <Field label={t("orders.deliveryFee")} type="number" step="0.01" min="0" value={String(l.delivery_fee)} onChange={(e) => setL({ ...l, delivery_fee: e.target.value })} />}
          <TextArea label={t("common.description")} value={String(l.description || "")} onChange={(e) => setL({ ...l, description: e.target.value })} />
          <ErrorBox error={err} />
          <Button type="submit" size="lg">{t("seller.publish")}</Button>
        </form>
      </Modal>
      <Modal open={!!editListing} onClose={() => setEditListing(null)} title={editListing?.title || ""}>
        {editListing && <EditListing listing={editListing} onDone={() => { setEditListing(null); qc.invalidateQueries({ queryKey: ["my-listings"] }); }} />}
      </Modal>
    </>
  );
}

function EditListing({ listing, onDone }: { listing: Listing; onDone: () => void }) {
  const t = useT();
  const [f, setF] = useState({ price_per_unit: listing.price_per_unit, quantity_available: listing.quantity_available, status: listing.status === "active" || listing.status === "paused" || listing.status === "draft" ? listing.status : "" });
  const [err, setErr] = useState<unknown>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await patch(`/marketplace/listings/${listing.id}`, clean({ ...f, version: listing.version }));
      onDone();
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <form className="form" onSubmit={submit}>
      <Field label={t("seller.pricePerUnit")} type="number" step="0.01" min="0.01" value={f.price_per_unit} onChange={(e) => setF({ ...f, price_per_unit: e.target.value })} />
      <Field label={t("seller.quantity")} type="number" step="0.001" min="0" value={f.quantity_available} onChange={(e) => setF({ ...f, quantity_available: e.target.value })} />
      {f.status && <Select label={t("common.status")} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })} options={["active", "paused", "draft"].map((s) => ({ value: s, label: t(`enum.${s}`) }))} />}
      <ErrorBox error={err} />
      <Button type="submit">{t("common.save")}</Button>
    </form>
  );
}

function SellerProfileForm({ initial, onSaved }: { initial: { business_name: string; seller_type: string; description: string | null; district: string | null; state: string | null; pincode: string | null } | null; onSaved: () => void }) {
  const t = useT();
  const label = useEnumLabel();
  const [f, setF] = useState({ business_name: initial?.business_name || "", seller_type: initial?.seller_type || "farmer", description: initial?.description || "", district: initial?.district || "", state: initial?.state || "", pincode: initial?.pincode || "" });
  const [err, setErr] = useState<unknown>(null);
  const [ok, setOk] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      await put("/marketplace/seller-profile", clean(f));
      setOk(true);
      onSaved();
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <>
      {!initial && <PageHeader title={t("seller.setup")} subtitle={t("seller.setupSub")} />}
      <Card>
        <form className="form" onSubmit={submit}>
          <Field label={t("seller.businessName")} required minLength={2} value={f.business_name} onChange={(e) => setF({ ...f, business_name: e.target.value })} />
          <Select label={t("seller.type")} value={f.seller_type} onChange={(e) => setF({ ...f, seller_type: e.target.value })} options={["farmer", "supplier", "trader", "company"].map((x) => ({ value: x, label: label(x) }))} />
          <TextArea label={t("common.description")} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
          <div className="form-grid">
            <Field label={t("farm.district")} value={f.district} onChange={(e) => setF({ ...f, district: e.target.value })} />
            <Field label={t("farm.state")} value={f.state} onChange={(e) => setF({ ...f, state: e.target.value })} />
            <Field label={t("farm.pincode")} inputMode="numeric" pattern="[0-9]{4,10}" value={f.pincode} onChange={(e) => setF({ ...f, pincode: e.target.value })} />
          </div>
          {ok && <Notice tone="success">{t("common.saved")}</Notice>}
          <ErrorBox error={err} />
          <Button type="submit" size="lg">{t("common.save")}</Button>
        </form>
      </Card>
    </>
  );
}
