/**
 * Buyer marketplace: search with category-specific filters, product page, server-side cart and checkout.
 * Every number shown comes from the server; the browser never decides a price or a total.
 */
import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bell, Bookmark, BookmarkCheck, ChevronRight, Egg, Filter, Leaf, MapPin, Package, Search, Share2, ShieldAlert,
  ShieldCheck, ShoppingBasket, Store, Truck, Warehouse, Wheat, Wrench, X, Bird, Pill, Sprout,
} from "lucide-react";
import { Badge, Button, Card, Check, EmptyState, ErrorBox, Field, LinkButton, Loading, Modal, Notice, PageHeader, Select, TextArea } from "../components/ui";
import { useEnumLabel, useT } from "../i18n";
import { ApiError, del, get, newId, post, put, qs } from "../lib/api";
import { useAuth } from "../lib/auth";
import { cartActions, useCart, type CartGroup, type CartLine } from "../lib/cart";
import { fmt } from "../lib/format";
import type { Listing, MarketCategory, Order } from "../lib/types";
import { Stars } from "./Market";

/* ------------------------------------------------------------------ shared */

export function useCategories() {
  return useQuery({ queryKey: ["market-categories"], queryFn: () => get<MarketCategory[]>("/market/categories"), staleTime: 300_000 });
}

export function categoryIndex(tree: MarketCategory[] | undefined) {
  const m = new Map<string, MarketCategory & { parent?: string }>();
  (tree || []).forEach((c) => {
    m.set(c.code, c);
    c.children.forEach((s) => m.set(s.code, { ...s, parent: c.code }));
  });
  return m;
}

const CAT_ICONS: Record<string, typeof Bird> = {
  live_birds: Bird, eggs: Egg, chicks: Sprout, meat: Package, feed: Wheat, medicine: Pill, equipment: Wrench,
  other: Warehouse, manure: Leaf,
};

export function CategoryIcon({ code, size = 22 }: { code: string; size?: number }) {
  const I = CAT_ICONS[code] || Package;
  return <I size={size} aria-hidden="true" />;
}

export function useCanBuy() {
  const { user, hasRole } = useAuth();
  return !!user && hasRole("buyer", "seller");
}

export function useSaveListing() {
  const qc = useQueryClient();
  return async (l: Listing, on: boolean) => {
    if (on) await put(`/buyer/saved/listings/${l.id}`, {});
    else await del(`/buyer/saved/listings/${l.id}`);
    qc.invalidateQueries({ queryKey: ["market-search"] });
    qc.invalidateQueries({ queryKey: ["saved-listings"] });
    qc.invalidateQueries({ queryKey: ["listing", String(l.id)] });
    qc.invalidateQueries({ queryKey: ["buyer-dashboard"] });
  };
}

function VerifiedBadge({ badges }: { badges: string[] }) {
  const t = useT();
  if (!badges.length) return null;
  return (
    <span className="shop-verified" title={badges.map((b) => t(`verif.${b}`)).join(", ")}>
      <ShieldCheck size={14} aria-hidden="true" /> {t("shop.verifiedSeller")}
    </span>
  );
}

export function ListingCard({ l, cats, onToggleSave }: { l: Listing; cats: ReturnType<typeof categoryIndex>; onToggleSave?: (l: Listing, on: boolean) => void }) {
  const t = useT();
  const label = useEnumLabel();
  const cat = cats.get(l.category);
  const sub = l.subcategory ? cats.get(l.subcategory) : undefined;
  const [busy, setBusy] = useState(false);
  return (
    <article className="shop-card">
      <Link to={`/market/listings/${l.id}`} className="shop-card-link">
        <div className="shop-card-top">
          <span className="shop-cat-icon">
            <CategoryIcon code={l.category} />
          </span>
          <span className="shop-card-cat">{sub?.name || cat?.name || label(l.category)}</span>
          {l.restricted && (
            <Badge tone="warn">
              <ShieldAlert size={12} aria-hidden="true" /> {t("shop.restricted")}
            </Badge>
          )}
        </div>
        <h3 className="shop-card-title">{l.title}</h3>
        <p className="shop-price">
          {fmt.money(l.price_per_unit)} <small>/ {l.unit}</small>
        </p>
        <p className="shop-card-meta">
          {t("shop.inStock", { n: fmt.num(l.quantity_available, 2), unit: l.unit })} · {t("shop.minShort", { n: fmt.num(l.min_order_qty, 2) })}
        </p>
        <p className="shop-card-seller">
          <Store size={14} aria-hidden="true" /> <span>{l.seller_name || t("shop.seller")}</span>
          {l.seller_rating?.average && <Stars value={l.seller_rating.average} />}
        </p>
        <VerifiedBadge badges={l.seller_badges} />
        <p className="shop-card-foot">
          {(l.district || l.state) && (
            <span>
              <MapPin size={13} aria-hidden="true" /> {[l.district, l.state].filter(Boolean).join(", ")}
            </span>
          )}
          {l.allows_delivery && (
            <span>
              <Truck size={13} aria-hidden="true" /> {t("shop.delivery")}
            </span>
          )}
          {l.allows_pickup && <span>{t("shop.pickup")}</span>}
        </p>
      </Link>
      {onToggleSave && !l.mine && (
        <button
          type="button"
          className={`shop-save ${l.saved ? "is-on" : ""}`}
          aria-pressed={!!l.saved}
          aria-label={l.saved ? t("shop.unsave") : t("shop.save")}
          title={l.saved ? t("shop.unsave") : t("shop.save")}
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              await onToggleSave(l, !l.saved);
            } finally {
              setBusy(false);
            }
          }}
        >
          {l.saved ? <BookmarkCheck size={18} /> : <Bookmark size={18} />}
        </button>
      )}
    </article>
  );
}

export function SkeletonCards({ n = 6 }: { n?: number }) {
  return (
    <div className="shop-grid" aria-hidden="true">
      {Array.from({ length: n }).map((_, i) => (
        <div key={i} className="shop-card shop-skel">
          <span />
          <span />
          <span />
        </div>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ search */

const FILTER_KEYS = ["q", "category", "subcategory", "state", "district", "min_price", "max_price", "min_qty", "max_moq", "delivery", "pickup", "verified", "audience", "sort"] as const;
const RECENT_KEY = "ovelo.recentSearches";

function recentSearches(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string").slice(0, 6) : [];
  } catch {
    return [];
  }
}
function pushRecent(q: string) {
  const next = [q, ...recentSearches().filter((x) => x.toLowerCase() !== q.toLowerCase())].slice(0, 6);
  localStorage.setItem(RECENT_KEY, JSON.stringify(next));
}

interface SearchPage {
  items: Listing[];
  total: number;
  has_more: boolean;
  offset: number;
}

function SearchBox({ initial, onSearch }: { initial: string; onSearch: (q: string) => void }) {
  const t = useT();
  const nav = useNavigate();
  const [q, setQ] = useState(initial);
  const [open, setOpen] = useState(false);
  const [debounced, setDebounced] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => setQ(initial), [initial]);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(q.trim()), 250);
    return () => clearTimeout(id);
  }, [q]);
  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  const { data: sug } = useQuery({
    queryKey: ["market-suggest", debounced],
    queryFn: () => get<{ products: string[]; categories: { code: string; name: string; parent_code: string | null }[]; sellers: { seller_id: number; business_name: string }[] }>(`/market/suggest${qs({ q: debounced })}`),
    enabled: open && debounced.length >= 2,
    staleTime: 60_000,
  });
  const recents = open && !q.trim() ? recentSearches() : [];
  const go = (term: string) => {
    setOpen(false);
    if (term.trim()) pushRecent(term.trim());
    onSearch(term.trim());
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    go(q);
  };
  const hasSug = !!sug && (sug.products.length || sug.categories.length || sug.sellers.length);
  return (
    <div className="shop-search" ref={box}>
      <form role="search" onSubmit={submit} className="shop-search-form">
        <Search size={18} aria-hidden="true" className="shop-search-ico" />
        <input
          type="search"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
          placeholder={t("shop.searchPh")}
          aria-label={t("shop.searchLabel")}
          autoComplete="off"
        />
        <Button type="submit">{t("market.searchBtn")}</Button>
      </form>
      {open && (recents.length > 0 || hasSug) && (
        <div className="shop-suggest" role="listbox" aria-label={t("shop.suggestions")}>
          {recents.length > 0 && (
            <div>
              <p className="shop-suggest-h">{t("shop.recentSearches")}</p>
              {recents.map((r) => (
                <button key={r} type="button" role="option" aria-selected={false} onClick={() => go(r)}>
                  {r}
                </button>
              ))}
            </div>
          )}
          {sug?.products.length ? (
            <div>
              <p className="shop-suggest-h">{t("shop.products")}</p>
              {sug.products.map((p) => (
                <button key={p} type="button" role="option" aria-selected={false} onClick={() => go(p)}>
                  {p}
                </button>
              ))}
            </div>
          ) : null}
          {sug?.categories.length ? (
            <div>
              <p className="shop-suggest-h">{t("shop.categories")}</p>
              {sug.categories.map((c) => (
                <button
                  key={c.code}
                  type="button"
                  role="option"
                  aria-selected={false}
                  onClick={() => {
                    setOpen(false);
                    nav(`/market${qs(c.parent_code ? { category: c.parent_code, subcategory: c.code } : { category: c.code })}`);
                  }}
                >
                  {c.name}
                </button>
              ))}
            </div>
          ) : null}
          {sug?.sellers.length ? (
            <div>
              <p className="shop-suggest-h">{t("shop.suppliers")}</p>
              {sug.sellers.map((s) => (
                <button
                  key={s.seller_id}
                  type="button"
                  role="option"
                  aria-selected={false}
                  onClick={() => {
                    setOpen(false);
                    nav(`/market/suppliers/${s.seller_id}`);
                  }}
                >
                  <Store size={14} aria-hidden="true" /> {s.business_name}
                </button>
              ))}
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}

export function MarketPage() {
  const t = useT();
  const canBuy = useCanBuy();
  const { data: tree } = useCategories();
  const cats = useMemo(() => categoryIndex(tree), [tree]);
  const [params, setParams] = useSearchParams();
  const [showFilters, setShowFilters] = useState(false);
  const [saveOpen, setSaveOpen] = useState(false);
  const toggleSave = useSaveListing();
  const filters: Record<string, string> = {};
  FILTER_KEYS.forEach((k) => {
    const v = params.get(k);
    if (v) filters[k] = v;
  });
  const attrParams: Record<string, string> = {};
  params.forEach((v, k) => {
    if (v && (k.startsWith("a_") || k.startsWith("amin_") || k.startsWith("amax_"))) attrParams[k] = v;
  });
  const query = { ...filters, ...attrParams };
  const category = filters.category ? cats.get(filters.category) : undefined;
  const search = useInfiniteQuery({
    queryKey: ["market-search", query],
    queryFn: ({ pageParam }) => get<SearchPage>(`/market/search${qs({ ...query, limit: 24, offset: pageParam })}`),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.has_more ? last.offset + last.items.length : undefined),
  });
  const items = search.data?.pages.flatMap((p) => p.items) || [];
  const total = search.data?.pages[0]?.total ?? 0;

  const set = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    Object.entries(patch).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    setParams(next, { replace: false });
  };
  const pickCategory = (code: string | null) => {
    const next = new URLSearchParams();
    if (filters.q) next.set("q", filters.q);
    if (code) next.set("category", code);
    setParams(next);
  };
  const clearAll = () => setParams(new URLSearchParams());
  const chips: { key: string; label: string; clear: () => void }[] = [];
  if (filters.q) chips.push({ key: "q", label: `“${filters.q}”`, clear: () => set({ q: null }) });
  if (category) chips.push({ key: "category", label: category.name, clear: () => pickCategory(null) });
  if (filters.subcategory) chips.push({ key: "sub", label: cats.get(filters.subcategory)?.name || filters.subcategory, clear: () => set({ subcategory: null }) });
  if (filters.state) chips.push({ key: "state", label: filters.state, clear: () => set({ state: null }) });
  if (filters.district) chips.push({ key: "district", label: filters.district, clear: () => set({ district: null }) });
  if (filters.min_price || filters.max_price) chips.push({ key: "price", label: `₹${filters.min_price || "0"}–${filters.max_price || "∞"}`, clear: () => set({ min_price: null, max_price: null }) });
  if (filters.min_qty) chips.push({ key: "min_qty", label: t("shop.chipMinQty", { n: filters.min_qty }), clear: () => set({ min_qty: null }) });
  if (filters.max_moq) chips.push({ key: "max_moq", label: t("shop.chipMaxMoq", { n: filters.max_moq }), clear: () => set({ max_moq: null }) });
  if (filters.delivery) chips.push({ key: "delivery", label: t("shop.delivery"), clear: () => set({ delivery: null }) });
  if (filters.pickup) chips.push({ key: "pickup", label: t("shop.pickup"), clear: () => set({ pickup: null }) });
  if (filters.verified) chips.push({ key: "verified", label: t("shop.verifiedSeller"), clear: () => set({ verified: null }) });
  if (filters.audience) chips.push({ key: "audience", label: t(`market.${filters.audience}`), clear: () => set({ audience: null }) });
  Object.keys(attrParams).forEach((k) => {
    const key = k.replace(/^a_|^amin_|^amax_/, "");
    const def = category?.attributes.find((a) => a.key === key);
    const prefix = k.startsWith("amin_") ? "≥ " : k.startsWith("amax_") ? "≤ " : "";
    chips.push({ key: k, label: `${def?.label || key}: ${prefix}${attrParams[k]}${def?.unit ? ` ${def.unit}` : ""}`, clear: () => set({ [k]: null }) });
  });
  const narrowed = chips.length > 0;

  return (
    <>
      <PageHeader title={t("nav.market")} subtitle={t("shop.subtitle")} actions={canBuy ? <LinkButton to="/market/suppliers" variant="secondary">{t("shop.findSuppliers")}</LinkButton> : undefined} />
      <SearchBox initial={filters.q || ""} onSearch={(q) => set({ q: q || null, sort: q ? "relevance" : filters.sort || null })} />
      <nav className="shop-cats" aria-label={t("shop.categories")}>
        <button type="button" className={`shop-cat ${!filters.category ? "is-on" : ""}`} aria-pressed={!filters.category} onClick={() => pickCategory(null)}>
          {t("shop.allProducts")}
        </button>
        {(tree || []).map((c) => (
          <button key={c.code} type="button" className={`shop-cat ${filters.category === c.code ? "is-on" : ""}`} aria-pressed={filters.category === c.code} onClick={() => pickCategory(c.code)}>
            <CategoryIcon code={c.code} size={16} /> {c.name}
            {c.active_listings ? <small>{c.active_listings}</small> : null}
          </button>
        ))}
      </nav>
      {category && category.children.length > 0 && (
        <div className="shop-subcats" role="group" aria-label={t("shop.subcategory")}>
          {category.children.map((s) => (
            <button key={s.code} type="button" className={`chip-btn ${filters.subcategory === s.code ? "is-on" : ""}`} aria-pressed={filters.subcategory === s.code} onClick={() => set({ subcategory: filters.subcategory === s.code ? null : s.code })}>
              {s.name}
              {s.active_listings ? <small> {s.active_listings}</small> : null}
            </button>
          ))}
        </div>
      )}
      {category?.restricted && <Notice tone="warn">{category.restriction_note || t("shop.restrictedNote")}</Notice>}

      <div className="shop-layout">
        <aside className={`shop-filters ${showFilters ? "is-open" : ""}`} aria-label={t("shop.filters")}>
          <div className="shop-filters-head">
            <h2>{t("shop.filters")}</h2>
            <button type="button" className="icon-btn shop-filters-close" aria-label={t("common.close")} onClick={() => setShowFilters(false)}>
              <X size={18} />
            </button>
          </div>
          <FilterPanel filters={filters} attrParams={attrParams} category={category} onChange={set} />
          <Button variant="secondary" className="shop-filters-done" onClick={() => setShowFilters(false)}>
            {t("shop.showResults", { n: total })}
          </Button>
        </aside>
        <section className="shop-results" aria-live="polite">
          <div className="shop-toolbar">
            <button type="button" className="btn btn-secondary btn-sm shop-filter-toggle" onClick={() => setShowFilters(true)}>
              <Filter size={16} aria-hidden="true" /> {t("shop.filters")}
              {chips.length ? <span className="dot-count">{chips.length}</span> : null}
            </button>
            <p className="shop-count">{search.isLoading ? t("common.loading") : t("shop.resultCount", { n: total })}</p>
            <Select
              label={t("market.sort")}
              value={filters.sort || (filters.q ? "relevance" : "newest")}
              onChange={(e) => set({ sort: e.target.value })}
              options={["relevance", "newest", "price_asc", "price_desc", "qty_desc"].map((s) => ({ value: s, label: t(`shop.sort.${s}`) }))}
            />
          </div>
          {narrowed && (
            <div className="shop-chips" aria-label={t("shop.activeFilters")}>
              {chips.map((c) => (
                <button key={c.key} type="button" className="shop-chip" onClick={c.clear} aria-label={t("shop.removeFilter", { f: c.label })}>
                  {c.label} <X size={13} aria-hidden="true" />
                </button>
              ))}
              <button type="button" className="shop-clear" onClick={clearAll}>
                {t("shop.clearAll")}
              </button>
            </div>
          )}
          <ErrorBox error={search.error} onRetry={() => search.refetch()} />
          {search.isLoading ? (
            <SkeletonCards />
          ) : !items.length ? (
            <EmptyState
              icon="🔎"
              title={narrowed ? t("shop.noMatches") : t("empty.listings")}
              body={narrowed ? t("shop.noMatchesBody") : t("shop.emptyMarketBody")}
              action={
                <div className="vw-actions">
                  {narrowed && (
                    <Button variant="secondary" onClick={clearAll}>
                      {t("shop.clearAll")}
                    </Button>
                  )}
                  {(filters.district || filters.state) && (
                    <Button variant="secondary" onClick={() => set({ district: null, state: null })}>
                      <MapPin size={15} aria-hidden="true" /> {t("shop.widenArea")}
                    </Button>
                  )}
                  {canBuy && narrowed && (
                    <Button onClick={() => setSaveOpen(true)}>
                      <Bell size={15} aria-hidden="true" /> {t("shop.notifyMe")}
                    </Button>
                  )}
                  {canBuy && (
                    <LinkButton to="/market/suppliers" variant="secondary">
                      {t("shop.findSuppliers")}
                    </LinkButton>
                  )}
                </div>
              }
            />
          ) : (
            <>
              <div className="shop-grid">
                {items.map((l) => (
                  <ListingCard key={l.id} l={l} cats={cats} onToggleSave={canBuy ? toggleSave : undefined} />
                ))}
              </div>
              <div className="shop-more">
                {search.hasNextPage ? (
                  <Button variant="secondary" loading={search.isFetchingNextPage} onClick={() => search.fetchNextPage()}>
                    {t("shop.loadMore")}
                  </Button>
                ) : (
                  <p className="muted small">{t("shop.endOfResults", { n: total })}</p>
                )}
                {canBuy && narrowed && (
                  <button type="button" className="shop-clear" onClick={() => setSaveOpen(true)}>
                    <Bell size={14} aria-hidden="true" /> {t("shop.saveSearch")}
                  </button>
                )}
              </div>
            </>
          )}
        </section>
      </div>
      <SaveSearchModal open={saveOpen} onClose={() => setSaveOpen(false)} filters={filters} defaultName={[filters.q, category?.name, filters.district || filters.state].filter(Boolean).join(" · ") || t("shop.mySearch")} />
    </>
  );
}

function FilterPanel({ filters, attrParams, category, onChange }: { filters: Record<string, string>; attrParams: Record<string, string>; category?: MarketCategory; onChange: (p: Record<string, string | null>) => void }) {
  const t = useT();
  // Text inputs apply on blur / Enter so typing doesn't fire a search per keystroke.
  const [local, setLocal] = useState<Record<string, string>>({});
  useEffect(() => setLocal({}), [filters.category]);
  const val = (k: string) => (k in local ? local[k] : filters[k] ?? attrParams[k] ?? "");
  const commit = (k: string) => {
    if (!(k in local)) return;
    onChange({ [k]: local[k].trim() || null });
  };
  const text = (k: string, label: string, type = "text", extra: Record<string, string> = {}) => (
    <Field
      label={label}
      type={type}
      inputMode={type === "number" ? "decimal" : undefined}
      min={type === "number" ? "0" : undefined}
      value={val(k)}
      onChange={(e) => setLocal({ ...local, [k]: e.target.value })}
      onBlur={() => commit(k)}
      onKeyDown={(e) => e.key === "Enter" && commit(k)}
      {...extra}
    />
  );
  const flag = (k: string, label: string) => <Check label={label} checked={filters[k] === "true"} onChange={(e) => onChange({ [k]: e.target.checked ? "true" : null })} />;
  return (
    <div className="shop-filter-groups">
      <fieldset>
        <legend>{t("shop.fLocation")}</legend>
        {text("state", t("farm.state"))}
        {text("district", t("farm.district"))}
      </fieldset>
      <fieldset>
        <legend>{t("shop.fPrice")}</legend>
        <div className="shop-range">
          {text("min_price", t("shop.min"), "number")}
          {text("max_price", t("shop.max"), "number")}
        </div>
      </fieldset>
      <fieldset>
        <legend>{t("shop.fQuantity")}</legend>
        {text("min_qty", t("shop.minAvailable"), "number")}
        {text("max_moq", t("shop.maxMoq"), "number")}
      </fieldset>
      {category && category.attributes.length > 0 && (
        <fieldset>
          <legend>{t("shop.fDetails", { c: category.name })}</legend>
          {category.attributes.map((a) =>
            a.type === "number" ? (
              <div className="shop-range" key={a.key}>
                {text(`amin_${a.key}`, `${a.label} ${t("shop.minShortLabel")}${a.unit ? ` (${a.unit})` : ""}`, "number")}
                {text(`amax_${a.key}`, `${a.label} ${t("shop.maxShortLabel")}${a.unit ? ` (${a.unit})` : ""}`, "number")}
              </div>
            ) : a.type === "select" ? (
              <Select key={a.key} label={a.label} value={attrParams[`a_${a.key}`] || ""} placeholder={t("common.any")} onChange={(e) => onChange({ [`a_${a.key}`]: e.target.value || null })} options={(a.options || []).map((o) => ({ value: o, label: o.replace(/_/g, " ") }))} />
            ) : (
              <div key={a.key}>{text(`a_${a.key}`, a.label)}</div>
            ),
          )}
        </fieldset>
      )}
      <fieldset>
        <legend>{t("shop.fSeller")}</legend>
        {flag("verified", t("shop.verifiedOnly"))}
        {flag("delivery", t("shop.deliveryAvailable"))}
        {flag("pickup", t("shop.pickupAvailable"))}
        <Select label={t("market.buyerType")} value={filters.audience || ""} placeholder={t("common.all")} onChange={(e) => onChange({ audience: e.target.value || null })} options={[{ value: "household", label: t("market.household") }, { value: "business", label: t("market.business") }]} />
      </fieldset>
    </div>
  );
}

function SaveSearchModal({ open, onClose, filters, defaultName }: { open: boolean; onClose: () => void; filters: Record<string, string>; defaultName: string }) {
  const t = useT();
  const qc = useQueryClient();
  const [name, setName] = useState(defaultName);
  const [notify, setNotify] = useState(true);
  const [err, setErr] = useState<unknown>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (open) {
      setName(defaultName);
      setDone(false);
      setErr(null);
    }
  }, [open, defaultName]);
  const query: Record<string, string> = {};
  ["q", "category", "subcategory", "state", "district", "max_price", "delivery"].forEach((k) => filters[k] && (query[k] = filters[k]));
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await post("/buyer/saved-searches", { name, query, notify });
      qc.invalidateQueries({ queryKey: ["saved-searches"] });
      setDone(true);
    } catch (x) {
      setErr(x);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open={open} title={t("shop.saveSearch")} onClose={onClose}>
      {done ? (
        <>
          <Notice tone="success">{notify ? t("shop.alertOn") : t("shop.searchSaved")}</Notice>
          <div className="modal-actions">
            <LinkButton to="/saved?tab=searches" variant="secondary">
              {t("shop.manageAlerts")}
            </LinkButton>
            <Button onClick={onClose}>{t("common.close")}</Button>
          </div>
        </>
      ) : (
        <form className="form" onSubmit={save}>
          <ErrorBox error={err} />
          <Field label={t("shop.searchName")} required value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          <Check label={t("shop.notifyNew")} checked={notify} onChange={(e) => setNotify(e.target.checked)} />
          <p className="small muted">{t("shop.notifyHow")}</p>
          {!Object.keys(query).length && <Notice tone="warn">{t("shop.needFilter")}</Notice>}
          <div className="modal-actions">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("common.cancel")}
            </Button>
            <Button type="submit" loading={busy} disabled={!Object.keys(query).length || !name.trim()}>
              {t("common.save")}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  );
}

/* ------------------------------------------------------------------ product page */

export function ListingPage() {
  const t = useT();
  const label = useEnumLabel();
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { user } = useAuth();
  const canBuy = useCanBuy();
  const toggleSave = useSaveListing();
  const { data: tree } = useCategories();
  const cats = useMemo(() => categoryIndex(tree), [tree]);
  const { data: l, isLoading, error } = useQuery({ queryKey: ["listing", id], queryFn: () => get<Listing>(`/marketplace/listings/${id}`) });
  const { data: saved } = useQuery({ queryKey: ["saved-listings"], queryFn: () => get<Listing[]>("/buyer/saved/listings"), enabled: canBuy });
  const [qty, setQty] = useState("");
  const [busy, setBusy] = useState<"" | "cart" | "buy">("");
  const [err, setErr] = useState<unknown>(null);
  const [shared, setShared] = useState(false);
  useEffect(() => {
    if (canBuy && l && l.seller_id !== user?.id) post(`/buyer/views/${l.id}`).catch(() => undefined);
  }, [canBuy, l, user?.id]);
  if (isLoading) return <Loading />;
  if (error || !l) return <ErrorBox error={error} />;
  const own = user?.id === l.seller_id;
  const cat = cats.get(l.category);
  const sub = l.subcategory ? cats.get(l.subcategory) : undefined;
  const isSaved = !!saved?.some((s) => s.id === l.id);
  const q = qty || l.min_order_qty;
  const n = Number(q);
  const tooFew = n < Number(l.min_order_qty);
  const tooMany = n > Number(l.quantity_available);
  const available = l.status === "active" && Number(l.quantity_available) > 0;
  const addToCart = async (then: "cart" | "buy") => {
    setBusy(then);
    setErr(null);
    try {
      await cartActions(qc).put(l.id, String(q));
      if (then === "buy") nav("/cart");
      else nav("/cart");
    } catch (e) {
      setErr(e);
    } finally {
      setBusy("");
    }
  };
  const share = async () => {
    const url = window.location.href;
    try {
      if (navigator.share) await navigator.share({ title: l.title, url });
      else {
        await navigator.clipboard.writeText(url);
        setShared(true);
        setTimeout(() => setShared(false), 2500);
      }
    } catch {
      /* user closed the share sheet */
    }
  };
  return (
    <>
      <nav className="crumbs" aria-label={t("shop.breadcrumb")}>
        <Link to="/market">{t("nav.market")}</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <Link to={`/market${qs({ category: l.category })}`}>{cat?.name || label(l.category)}</Link>
        {sub && (
          <>
            <ChevronRight size={14} aria-hidden="true" />
            <Link to={`/market${qs({ category: l.category, subcategory: sub.code })}`}>{sub.name}</Link>
          </>
        )}
      </nav>
      <PageHeader
        title={l.title}
        subtitle={l.seller_name ? <Link to={`/market/suppliers/${l.seller_id}`}>{l.seller_name}</Link> : undefined}
        actions={
          <div className="vw-actions">
            {canBuy && !own && (
              <Button variant="secondary" onClick={() => toggleSave(l, !isSaved)} aria-pressed={isSaved}>
                {isSaved ? <BookmarkCheck size={16} aria-hidden="true" /> : <Bookmark size={16} aria-hidden="true" />} {isSaved ? t("shop.saved") : t("shop.save")}
              </Button>
            )}
            <Button variant="ghost" onClick={share}>
              <Share2 size={16} aria-hidden="true" /> {shared ? t("shop.linkCopied") : t("shop.share")}
            </Button>
          </div>
        }
      />
      <div className="shop-detail">
        <Card className="shop-detail-main">
          <div className="shop-detail-hero">
            <span className="shop-cat-icon big">
              <CategoryIcon code={l.category} size={34} />
            </span>
            <div>
              <p className="shop-price big">
                {fmt.money(l.price_per_unit)} <small>/ {l.unit}</small>
              </p>
              <p className="small muted">{t("shop.priceUpdated", { when: fmt.ago(l.updated_at || l.created_at) })}</p>
            </div>
          </div>
          {l.description && <p className="shop-desc">{l.description}</p>}
          <dl className="vw-dl vw-dl-wide">
            <div>
              <dt>{t("market.available")}</dt>
              <dd>{available ? `${fmt.num(l.quantity_available, 2)} ${l.unit}` : t("shop.notAvailable")}</dd>
            </div>
            <div>
              <dt>{t("market.minOrder")}</dt>
              <dd>
                {fmt.num(l.min_order_qty, 2)} {l.unit}
              </dd>
            </div>
            <div>
              <dt>{t("market.forBuyers")}</dt>
              <dd>{t(`market.audience.${l.audience}`)}</dd>
            </div>
            <div>
              <dt>{t("market.fulfillment")}</dt>
              <dd>
                {[l.allows_delivery && `${t("shop.delivery")} (${fmt.money(l.delivery_fee)})`, l.allows_pickup && t("shop.pickup")].filter(Boolean).join(" · ")}
              </dd>
            </div>
            <div>
              <dt>{t("market.location")}</dt>
              <dd>{[l.district, l.state].filter(Boolean).join(", ") || "—"}</dd>
            </div>
            {cat?.attributes
              .filter((a) => l.attributes?.[a.key])
              .map((a) => (
                <div key={a.key}>
                  <dt>{a.label}</dt>
                  <dd>
                    {String(l.attributes![a.key]).replace(/_/g, " ")}
                    {a.unit ? ` ${a.unit}` : ""}
                  </dd>
                </div>
              ))}
          </dl>
          <p className="small muted">{t("shop.taxNote")}</p>
        </Card>
        <div className="shop-detail-side">
          <Card title={t("shop.buy")}>
            {l.restricted ? (
              <Notice tone="warn">{cat?.restriction_note || t("shop.restrictedNote")}</Notice>
            ) : !available ? (
              <Notice tone="warn">{t("shop.notAvailableBody")}</Notice>
            ) : own ? (
              <Notice>{t("market.ownListing")}</Notice>
            ) : canBuy ? (
              <div className="form">
                <ErrorBox error={err} />
                <Field
                  label={`${t("inventory.quantity")} (${l.unit})`}
                  type="number"
                  inputMode="decimal"
                  step="0.001"
                  min={l.min_order_qty}
                  max={l.quantity_available}
                  value={qty}
                  placeholder={l.min_order_qty}
                  onChange={(e) => setQty(e.target.value)}
                  error={tooFew ? t("shop.belowMin", { n: fmt.num(l.min_order_qty, 2), unit: l.unit }) : tooMany ? t("shop.overStock", { n: fmt.num(l.quantity_available, 2), unit: l.unit }) : undefined}
                />
                <p className="shop-estimate">
                  {t("shop.estimate")}: <strong>{fmt.money(n * Number(l.price_per_unit))}</strong>
                  <small className="muted"> {t("shop.estimateNote")}</small>
                </p>
                <div className="vw-actions">
                  <Button size="lg" loading={busy === "buy"} disabled={tooFew || tooMany || !n} onClick={() => addToCart("buy")}>
                    {t("shop.buyNow")}
                  </Button>
                  <Button size="lg" variant="secondary" loading={busy === "cart"} disabled={tooFew || tooMany || !n} onClick={() => addToCart("cart")}>
                    <ShoppingBasket size={16} aria-hidden="true" /> {t("market.addToCart")}
                  </Button>
                </div>
                <p className="small muted">{t("shop.noReserve")}</p>
              </div>
            ) : user ? (
              <Notice>{t("shop.needBuyerRole")}</Notice>
            ) : (
              <LinkButton to="/login">{t("market.loginToBuy")}</LinkButton>
            )}
          </Card>
          <SellerSummary sellerId={l.seller_id} />
        </div>
      </div>
    </>
  );
}

function SellerSummary({ sellerId }: { sellerId: number }) {
  const t = useT();
  const { data: s } = useQuery({
    queryKey: ["seller", sellerId],
    queryFn: () => get<{ business_name: string; description: string | null; district: string | null; state: string | null; badges: string[]; rating: { average: string | null; reviews: number; completed_orders: number }; reviews: { id: number; overall: number; comment: string | null; seller_response: string | null }[] }>(`/marketplace/sellers/${sellerId}`),
  });
  if (!s) return null;
  return (
    <Card title={t("market.aboutSeller")} actions={<Link className="vw-link small" to={`/market/suppliers/${sellerId}`}>{t("shop.viewSupplier")}</Link>}>
      <h3 className="shop-seller-name">{s.business_name}</h3>
      <p className="small muted">{[s.district, s.state].filter(Boolean).join(", ")}</p>
      <VerifiedBadge badges={s.badges} />
      <p className="small">
        {s.rating.average ? <Stars value={s.rating.average} /> : <span className="muted">{t("shop.noReviewsYet")}</span>} · {t("market.reviewsCount", { n: s.rating.reviews })} · {t("market.completedOrders", { n: s.rating.completed_orders })}
      </p>
      {s.reviews.slice(0, 3).map((r) => (
        <blockquote key={r.id} className="shop-review">
          <Stars value={r.overall} /> {r.comment}
          {r.seller_response && <p className="small muted">↳ {r.seller_response}</p>}
        </blockquote>
      ))}
    </Card>
  );
}

/* ------------------------------------------------------------------ cart & checkout */

interface Address {
  id: number;
  label: string;
  formatted: string;
  is_default: boolean;
}

function problemText(t: ReturnType<typeof useT>, p: string, l: CartLine) {
  return t(`shop.problem.${p}`, { min: fmt.num(l.min_order_qty, 2), max: fmt.num(l.quantity_available, 2), unit: l.unit });
}

function QtyInput({ line, onCommit }: { line: CartLine; onCommit: (q: string) => void }) {
  const t = useT();
  const [v, setV] = useState(line.quantity);
  useEffect(() => setV(String(Number(line.quantity))), [line.quantity]);
  const commit = () => {
    if (v && Number(v) > 0 && Number(v) !== Number(line.quantity)) onCommit(v);
    else setV(String(Number(line.quantity)));
  };
  return (
    <input
      className="qty-input"
      type="number"
      inputMode="decimal"
      min="0.001"
      step="0.001"
      aria-label={t("shop.qtyFor", { item: line.title })}
      value={v}
      onChange={(e) => setV(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
    />
  );
}

export function CartPage() {
  const t = useT();
  const qc = useQueryClient();
  const canBuy = useCanBuy();
  const { data: cart, isLoading, error } = useCart(canBuy);
  const { data: addresses = [] } = useQuery({ queryKey: ["buyer-addresses"], queryFn: () => get<Address[]>("/buyer/addresses"), enabled: canBuy });
  const [err, setErr] = useState<unknown>(null);
  const act = cartActions(qc);
  const run = async (fn: () => Promise<unknown>) => {
    setErr(null);
    try {
      await fn();
    } catch (e) {
      setErr(e);
    }
  };
  if (!canBuy) return <EmptyState icon="🧺" title={t("shop.needBuyerRole")} />;
  if (isLoading) return <Loading />;
  if (error || !cart) return <ErrorBox error={error} />;
  const empty = !cart.groups.length;
  return (
    <>
      <PageHeader title={t("nav.cart")} subtitle={t("shop.cartSub")} />
      <ErrorBox error={err} />
      {empty && (
        <EmptyState
          icon="🧺"
          title={t("empty.cart")}
          body={cart.saved_for_later.length ? t("shop.cartEmptyHasSaved") : t("shop.cartEmptyBody")}
          action={
            <div className="vw-actions">
              <LinkButton to="/market">{t("shop.browse")}</LinkButton>
              <LinkButton to="/saved" variant="secondary">
                {t("shop.savedProducts")}
              </LinkButton>
            </div>
          }
        />
      )}
      {cart.groups.map((g) => (
        <SellerCheckout key={g.seller_id} g={g} addresses={addresses} run={run} />
      ))}
      {cart.saved_for_later.length > 0 && (
        <Card title={t("shop.savedForLater")} subtitle={t("shop.savedForLaterSub")}>
          <ul className="cart-lines">
            {cart.saved_for_later.map((l) => (
              <li key={l.listing_id} className="cart-line">
                <div className="cart-line-main">
                  <Link to={`/market/listings/${l.listing_id}`}>{l.title}</Link>
                  <span className="small muted">
                    {fmt.money(l.price_per_unit)} / {l.unit} · {fmt.num(l.quantity, 2)} {l.unit}
                  </span>
                  {l.problems.map((p) => (
                    <span key={p} className="small tone-bad">
                      {problemText(t, p, l)}
                    </span>
                  ))}
                </div>
                <div className="cart-line-actions">
                  <Button size="sm" variant="secondary" disabled={l.problems.includes("unavailable")} onClick={() => run(() => act.put(l.listing_id, l.quantity, false))}>
                    {t("shop.moveToCart")}
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => run(() => act.remove(l.listing_id))}>
                    {t("common.remove")}
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Notice>{t("market.noWallet")}</Notice>
    </>
  );
}

function SellerCheckout({ g, addresses, run }: { g: CartGroup; addresses: Address[]; run: (fn: () => Promise<unknown>) => Promise<void> }) {
  const t = useT();
  const nav = useNavigate();
  const qc = useQueryClient();
  const act = cartActions(qc);
  const [fulfillment, setFulfillment] = useState<"delivery" | "pickup">(g.can_deliver ? "delivery" : "pickup");
  const def = addresses.find((a) => a.is_default) || addresses[0];
  const [addressId, setAddressId] = useState<string>(def ? String(def.id) : "new");
  const [address, setAddress] = useState("");
  const [note, setNote] = useState("");
  // One idempotency key per checkout attempt: a retry after a network error never creates a second order.
  const key = useRef(newId());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [confirm, setConfirm] = useState(false);
  useEffect(() => {
    if (addressId === "new" && def) setAddressId(String(def.id));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [def?.id]);
  useEffect(() => {
    if (fulfillment === "delivery" && !g.can_deliver) setFulfillment("pickup");
    if (fulfillment === "pickup" && !g.can_pickup && g.can_deliver) setFulfillment("delivery");
  }, [g.can_deliver, g.can_pickup, fulfillment]);
  const fee = fulfillment === "delivery" ? g.delivery_fee : "0";
  const total = fulfillment === "delivery" ? g.total_with_delivery : g.subtotal;
  const needsAddress = fulfillment === "delivery" && addressId === "new" && !address.trim();
  const blocked = !g.ok || needsAddress || (!g.can_deliver && !g.can_pickup);
  const place = async () => {
    setBusy(true);
    setErr(null);
    try {
      const o = await post<Order>(
        "/orders",
        {
          items: g.items.map((i) => ({ listing_id: i.listing_id, quantity: i.quantity })),
          fulfillment,
          delivery_address: fulfillment === "delivery" && addressId === "new" ? address : null,
          delivery_address_id: fulfillment === "delivery" && addressId !== "new" ? Number(addressId) : null,
          buyer_note: note || null,
        },
        { "Idempotency-Key": key.current },
      );
      key.current = newId();
      qc.invalidateQueries({ queryKey: ["cart"] });
      qc.invalidateQueries({ queryKey: ["orders"] });
      qc.invalidateQueries({ queryKey: ["buyer-dashboard"] });
      nav(`/orders/${o.id}`);
    } catch (e) {
      if (e instanceof ApiError && e.status < 500) key.current = newId(); // the server refused it: a fresh attempt next time
      setErr(e);
      act.refresh();
      setConfirm(false);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title={g.seller_name || t("shop.seller")} subtitle={t("shop.oneOrderPerSeller")} className="cart-group">
      <ul className="cart-lines">
        {g.items.map((l) => (
          <li key={l.listing_id} className={`cart-line ${l.problems.length ? "has-problem" : ""}`}>
            <div className="cart-line-main">
              <Link to={`/market/listings/${l.listing_id}`}>{l.title}</Link>
              <span className="small muted">
                {fmt.money(l.price_per_unit)} / {l.unit} · {t("shop.minShort", { n: fmt.num(l.min_order_qty, 2) })}
              </span>
              {l.price_changed && (
                <span className="cart-price-change small">
                  {t("shop.priceChanged", { from: fmt.money(l.price_when_added), to: fmt.money(l.price_per_unit) })}{" "}
                  <button type="button" className="vw-link small" onClick={() => run(() => act.acceptPrice(l.listing_id))}>
                    {t("shop.acceptPrice")}
                  </button>
                </span>
              )}
              {l.problems.map((p) => (
                <span key={p} className="small tone-bad">
                  {problemText(t, p, l)}
                </span>
              ))}
            </div>
            <div className="cart-line-qty">
              <QtyInput line={l} onCommit={(q) => run(() => act.put(l.listing_id, q))} />
              <span className="small muted">{l.unit}</span>
            </div>
            <strong className="cart-line-total">{fmt.money(l.line_total)}</strong>
            <div className="cart-line-actions">
              <Button size="sm" variant="ghost" onClick={() => run(() => act.put(l.listing_id, l.quantity, true))}>
                {t("shop.saveForLater")}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => run(() => act.remove(l.listing_id))}>
                {t("common.remove")}
              </Button>
            </div>
          </li>
        ))}
      </ul>
      <div className="cart-checkout">
        <div className="form">
          <div className="seg" role="radiogroup" aria-label={t("market.fulfillment")}>
            {g.can_deliver && (
              <button type="button" role="radio" aria-checked={fulfillment === "delivery"} className={`seg-btn ${fulfillment === "delivery" ? "selected" : ""}`} onClick={() => setFulfillment("delivery")}>
                <Truck size={16} aria-hidden="true" /> {t("shop.delivery")}
              </button>
            )}
            {g.can_pickup && (
              <button type="button" role="radio" aria-checked={fulfillment === "pickup"} className={`seg-btn ${fulfillment === "pickup" ? "selected" : ""}`} onClick={() => setFulfillment("pickup")}>
                <Store size={16} aria-hidden="true" /> {t("shop.pickup")}
              </button>
            )}
          </div>
          {!g.can_deliver && !g.can_pickup && <Notice tone="warn">{t("shop.mixedFulfillment")}</Notice>}
          {fulfillment === "delivery" && (
            <>
              <Select label={t("shop.deliverTo")} value={addressId} onChange={(e) => setAddressId(e.target.value)} options={[...addresses.map((a) => ({ value: String(a.id), label: `${a.label} — ${a.formatted}` })), { value: "new", label: t("shop.otherAddress") }]} />
              {addressId === "new" && <TextArea label={t("market.address")} required value={address} onChange={(e) => setAddress(e.target.value)} hint={t("shop.addressHint")} />}
            </>
          )}
          <Field label={t("market.note")} value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
        </div>
        <div className="cart-summary">
          <dl>
            <div>
              <dt>{t("shop.subtotal")}</dt>
              <dd>{fmt.money(g.subtotal)}</dd>
            </div>
            <div>
              <dt>{fulfillment === "delivery" ? t("shop.deliveryFee") : t("shop.pickup")}</dt>
              <dd>{fulfillment === "delivery" ? fmt.money(fee) : fmt.money(0)}</dd>
            </div>
            <div className="cart-total">
              <dt>{t("shop.total")}</dt>
              <dd>{fmt.money(total)}</dd>
            </div>
          </dl>
          <p className="small muted">{t("shop.taxNote")}</p>
          <ErrorBox error={err} />
          {!g.ok && <Notice tone="warn">{t("shop.fixProblems")}</Notice>}
          <Button size="lg" disabled={blocked} onClick={() => setConfirm(true)}>
            {t("shop.reviewOrder")}
          </Button>
        </div>
      </div>
      <Modal open={confirm} title={t("shop.confirmTitle")} onClose={() => setConfirm(false)}>
        <p>{t("shop.confirmBody", { seller: g.seller_name || t("shop.seller"), total: fmt.money(total) })}</p>
        <ul className="plain-list small">
          {g.items.map((l) => (
            <li key={l.listing_id}>
              {fmt.num(l.quantity, 2)} {l.unit} × {l.title} — {fmt.money(l.line_total)}
            </li>
          ))}
        </ul>
        <p className="small muted">{t("shop.confirmPay")}</p>
        <div className="modal-actions">
          <Button variant="ghost" onClick={() => setConfirm(false)}>
            {t("common.cancel")}
          </Button>
          <Button loading={busy} onClick={place}>
            {t("market.placeOrder")}
          </Button>
        </div>
      </Modal>
    </Card>
  );
}

export function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="shop-section">
      <div className="shop-section-head">
        <h2>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}
