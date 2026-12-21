"""Buyer workspace rules: category tree, listing search, saved-search alerts, business verification and cart checks.

Money is always computed here with Decimal; the browser only displays what the server returns."""
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import Numeric, case, cast, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import DomainError
from app.core.security import utcnow
from app.models import (
    BuyerProfile, BuyerVerificationEvent, CartItem, Farm, Listing, MarketCategory, SavedSearch, SellerProfile,
    Verification,
)
from app.models.buyer import INDIVIDUAL_TYPES
from app.models.marketplace import PRODUCT_CATEGORIES

CENT = Decimal("0.01")

# ------------------------------------------------------------------ categories


def category_map(db: Session) -> dict[str, MarketCategory]:
    return {c.code: c for c in db.scalars(select(MarketCategory))}


def category_tree(db: Session, include_inactive: bool = False) -> list[dict]:
    cats = list(db.scalars(select(MarketCategory).order_by(MarketCategory.sort_order, MarketCategory.name)))
    if not cats:  # reference data missing: fall back to the fixed top-level codes so the marketplace still works
        return [{"code": c, "name": c.replace("_", " ").capitalize(), "restricted": c == "medicine",
                 "restriction_note": None, "attributes": [], "is_active": True, "children": []}
                for c in PRODUCT_CATEGORIES]
    out, by_code = [], {}
    for c in cats:
        if not include_inactive and not c.is_active:
            continue
        node = {"code": c.code, "name": c.name, "restricted": c.restricted, "restriction_note": c.restriction_note,
                "attributes": c.attributes or [], "is_active": c.is_active, "sort_order": c.sort_order,
                "children": []}
        by_code[c.code] = node
    for c in cats:
        node = by_code.get(c.code)
        if node is None:
            continue
        if c.parent_code:
            parent = by_code.get(c.parent_code)
            if parent is not None:
                parent["children"].append(node)
        else:
            out.append(node)
    return out


def is_restricted(cats: dict[str, MarketCategory], category: str, subcategory: str | None = None) -> bool:
    for code in (category, subcategory):
        c = cats.get(code) if code else None
        if c is not None and c.restricted:
            return True
    return False


def clean_taxonomy(db: Session, category: str, subcategory: str | None, attributes: dict | None) -> tuple[str | None, dict | None]:
    """Validate a listing's subcategory and keep only attributes the category defines, with the right types."""
    cats = category_map(db)
    if subcategory:
        sub = cats.get(subcategory)
        if sub is None or sub.parent_code != category or not sub.is_active:
            raise DomainError("Choose a subcategory that belongs to this category")
    if not attributes:
        return subcategory, None
    parent = cats.get(category)
    defs = {a["key"]: a for a in (parent.attributes if parent else [])}
    clean: dict = {}
    for key, value in attributes.items():
        d = defs.get(key)
        if d is None or value in (None, ""):
            continue
        if d["type"] == "number":
            try:
                num = Decimal(str(value))
            except Exception:
                raise DomainError(f"{d['label']} must be a number")
            if num < 0:
                raise DomainError(f"{d['label']} can't be negative")
            clean[key] = str(num)
        elif d["type"] == "select":
            if value not in d.get("options", []):
                raise DomainError(f"Choose a valid {d['label'].lower()}")
            clean[key] = value
        else:
            clean[key] = str(value).strip()[:120]
    return subcategory, clean or None


# ------------------------------------------------------------------ search

SORTS = ("relevance", "newest", "price_asc", "price_desc", "qty_desc")
VERIFIED_SELLER_TYPES = ("business", "farm", "supplier", "identity")


def verified_seller_ids_subq():
    now = utcnow()
    return select(Verification.user_id).where(
        Verification.status == "approved", Verification.verification_type.in_(VERIFIED_SELLER_TYPES),
        or_(Verification.expires_at.is_(None), Verification.expires_at > now))


def search_stmt(db: Session, *, q: str | None = None, category: str | None = None, subcategory: str | None = None,
                state: str | None = None, district: str | None = None, audience: str | None = None,
                min_price: Decimal | None = None, max_price: Decimal | None = None, min_qty: Decimal | None = None,
                max_moq: Decimal | None = None, delivery: bool | None = None, pickup: bool | None = None,
                verified: bool | None = None, seller_id: int | None = None, attrs: dict[str, str] | None = None,
                attr_ranges: dict[str, tuple[Decimal | None, Decimal | None]] | None = None,
                sort: str = "newest", exclude_seller: int | None = None):
    """Build the listing query. Only active, in-stock listings are ever returned."""
    stmt = (select(Listing)
            .outerjoin(SellerProfile, SellerProfile.user_id == Listing.seller_id)
            .outerjoin(Farm, Farm.id == SellerProfile.farm_id)
            .where(Listing.status == "active", Listing.quantity_available > 0))
    relevance = None
    if q:
        term = q.strip()[:80]
        like = f"%{term}%"
        cat_codes = [c.code for c in db.scalars(select(MarketCategory).where(MarketCategory.name.ilike(like)))]
        conds = [Listing.title.ilike(like), Listing.description.ilike(like), SellerProfile.business_name.ilike(like),
                 Farm.name.ilike(like), Listing.district.ilike(like)]
        if cat_codes:
            conds += [Listing.category.in_(cat_codes), Listing.subcategory.in_(cat_codes)]
        stmt = stmt.where(or_(*conds))
        relevance = case((Listing.title.ilike(f"{term}%"), 0), (Listing.title.ilike(like), 1), else_=2)
    if category:
        stmt = stmt.where(Listing.category == category)
    if subcategory:
        stmt = stmt.where(Listing.subcategory == subcategory)
    if state:
        stmt = stmt.where(Listing.state.ilike(state.strip()))
    if district:
        stmt = stmt.where(Listing.district.ilike(district.strip()))
    if audience:
        stmt = stmt.where(Listing.audience.in_((audience, "both")))
    if min_price is not None:
        stmt = stmt.where(Listing.price_per_unit >= min_price)
    if max_price is not None:
        stmt = stmt.where(Listing.price_per_unit <= max_price)
    if min_qty is not None:
        stmt = stmt.where(Listing.quantity_available >= min_qty)
    if max_moq is not None:
        stmt = stmt.where(Listing.min_order_qty <= max_moq)
    if delivery:
        stmt = stmt.where(Listing.allows_delivery)
    if pickup:
        stmt = stmt.where(Listing.allows_pickup)
    if verified:
        stmt = stmt.where(Listing.seller_id.in_(verified_seller_ids_subq()))
    if seller_id:
        stmt = stmt.where(Listing.seller_id == seller_id)
    if exclude_seller:
        stmt = stmt.where(Listing.seller_id != exclude_seller)
    if attrs or attr_ranges:
        defs = {}
        parent = db.get(MarketCategory, category) if category else None
        if parent is not None:
            defs = {a["key"]: a for a in parent.attributes or []}
        for key, value in (attrs or {}).items():
            if key in defs and value:
                field = Listing.attributes[key].astext
                stmt = stmt.where(field.ilike(value.strip()) if defs[key]["type"] == "select"
                                  else field.ilike(f"%{value.strip()[:60]}%"))
        for key, (lo, hi) in (attr_ranges or {}).items():
            if key in defs and defs[key]["type"] == "number":
                num = cast(Listing.attributes[key].astext, Numeric)
                if lo is not None:
                    stmt = stmt.where(num >= lo)
                if hi is not None:
                    stmt = stmt.where(num <= hi)
    order = {
        "newest": [Listing.created_at.desc()],
        "price_asc": [Listing.price_per_unit.asc(), Listing.id.desc()],
        "price_desc": [Listing.price_per_unit.desc(), Listing.id.desc()],
        "qty_desc": [Listing.quantity_available.desc(), Listing.id.desc()],
        "relevance": [relevance, Listing.created_at.desc()] if relevance is not None else [Listing.created_at.desc()],
    }[sort if sort in SORTS else "newest"]
    return stmt, order


def count(db: Session, stmt) -> int:
    return db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0


# ------------------------------------------------------------------ saved-search alerts

ALERT_KEYS = ("q", "category", "subcategory", "state", "district", "max_price", "delivery")


def _matches(query: dict, l: Listing) -> bool:
    if query.get("category") and query["category"] != l.category:
        return False
    if query.get("subcategory") and query["subcategory"] != l.subcategory:
        return False
    for key in ("state", "district"):
        want = (query.get(key) or "").strip().lower()
        if want and want != (getattr(l, key) or "").strip().lower():
            return False
    if query.get("max_price"):
        try:
            if Decimal(l.price_per_unit) > Decimal(str(query["max_price"])):
                return False
        except Exception:
            return False
    if query.get("delivery") and not l.allows_delivery:
        return False
    term = (query.get("q") or "").strip().lower()
    if term and term not in f"{l.title} {l.description or ''}".lower():
        return False
    return True


def notify_saved_search_matches(db: Session, l: Listing) -> int:
    """One in-app notification per matching saved search when a listing becomes available. Returns how many."""
    if l.status != "active" or Decimal(l.quantity_available) <= 0:
        return 0
    from app.services.notifications import notify
    sent = 0
    rows = db.scalars(select(SavedSearch).where(
        SavedSearch.notify.is_(True), SavedSearch.user_id != l.seller_id,
        or_(SavedSearch.query["category"].astext.is_(None), SavedSearch.query["category"].astext == "",
            SavedSearch.query["category"].astext == l.category)))
    for s in rows:
        if not _matches(s.query or {}, l):
            continue
        n = notify(db, s.user_id, "market", f"New match for “{s.name}”", l.title,
                   link=f"/market/listings/{l.id}", dedup_key=f"saved-search:{s.id}:{l.id}")
        if n is not None:
            s.last_notified_at = utcnow()
            sent += 1
    return sent


# ------------------------------------------------------------------ buyer profile & verification

REQUIRED_FOR_REVIEW = ("business_name", "document_ids")
CREDENTIAL_FIELDS = ("buyer_type", "business_name", "tax_id", "business_registration_number", "document_ids")


def is_commercial(p: BuyerProfile | None) -> bool:
    return p is not None and p.buyer_type not in INDIVIDUAL_TYPES


def checklist(p: BuyerProfile | None, addresses: int) -> list[dict]:
    items = [
        ("type", p is not None),
        ("contact", p is not None and bool(p.contact_phone or p.district)),
        ("location", p is not None and bool(p.state and (p.district or p.city))),
        ("address", addresses > 0),
        ("preferences", p is not None and bool(p.preferred_categories)),
    ]
    if is_commercial(p):
        items.append(("business", bool(p.business_name and (p.tax_id or p.business_registration_number))))
        items.append(("verification", p.verification_status in ("pending", "verified")))
    return [{"key": k, "done": d} for k, d in items]


def missing_for_review(p: BuyerProfile) -> list[str]:
    missing = [f for f in REQUIRED_FOR_REVIEW if not getattr(p, f)]
    if not (p.tax_id or p.business_registration_number):
        missing.append("tax_or_registration")
    return missing


def snapshot(p: BuyerProfile) -> dict:
    return {f: getattr(p, f) for f in CREDENTIAL_FIELDS}


def set_status(db: Session, p: BuyerProfile, to: str, actor_id: int | None, note: str | None = None,
               evidence: str | None = None) -> BuyerVerificationEvent:
    ev = BuyerVerificationEvent(buyer_user_id=p.user_id, from_status=p.verification_status, to_status=to,
                                actor_id=actor_id, note=note, evidence=evidence, snapshot=snapshot(p))
    db.add(ev)
    p.verification_status = to
    p.status_note = note
    if to == "pending":
        p.submitted_at = utcnow()
    if to == "verified":
        p.verified_at = utcnow()
    return ev


# ------------------------------------------------------------------ cart


def line_total(qty: Decimal, price: Decimal) -> Decimal:
    return (Decimal(qty) * Decimal(price)).quantize(CENT, ROUND_HALF_UP)


def cart_line_problems(cats: dict, item: CartItem, l: Listing | None, buyer_id: int) -> list[str]:
    """Why a cart line can't be ordered right now. Empty means it passes today's checks (checkout re-checks)."""
    if l is None or l.status != "active":
        return ["unavailable"]
    problems = []
    if l.seller_id == buyer_id:
        problems.append("own_listing")
    if is_restricted(cats, l.category, l.subcategory):
        problems.append("restricted")
    if Decimal(l.quantity_available) <= 0:
        problems.append("unavailable")
    elif Decimal(item.quantity) > Decimal(l.quantity_available):
        problems.append("over_stock")
    if Decimal(item.quantity) < Decimal(l.min_order_qty):
        problems.append("below_moq")
    return problems

