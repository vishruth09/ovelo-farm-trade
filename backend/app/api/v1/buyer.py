"""Buyer workspace API (stage 1): profile and business verification, delivery addresses, categories, marketplace
search with category filters and suggestions, supplier discovery, saved items and alerts, recently viewed, the
server-side cart and the buyer dashboard. Admin: buyer verification review and category management.

Every figure comes from database rows. Nothing here takes or holds money."""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import distinct, func, or_, select

from app.api.deps import DB, AdminUser, CurrentUser, require_permission
from app.api.v1.marketplace import _listing_out, seller_rating, trust_badges
from app.core.errors import Conflict, DomainError, NotFound
from app.core.security import utcnow
from app.models import (
    BuyerProfile, BuyerVerificationEvent, CartItem, DeliveryAddress, Document, Listing, ListingView, MarketCategory,
    Order, PaymentReference, Role, SavedListing, SavedSearch, SavedSeller, SellerProfile, Transaction, User, UserRole,
)
from app.models.buyer import BUYER_TYPES, INDIVIDUAL_TYPES
from app.services import audit
from app.services import buyer as bs
from app.services.notifications import notify

router = APIRouter(tags=["buyer"])
BuyerUser = require_permission("market.buy")

ACTIVE_ORDER = ("PLACED", "ACCEPTED", "PREPARING", "READY", "OUT_FOR_DELIVERY", "DELIVERED", "DISPUTED")
UPCOMING_DELIVERY = ("ACCEPTED", "PREPARING", "READY", "OUT_FOR_DELIVERY")
OPEN_PAYMENT = ("unpaid", "pending", "failed")
CLOSED_ORDER = ("REJECTED", "CANCELLED", "FAILED", "REFUNDED")
GSTIN = r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$"


def _doc_meta(db, doc_id: int) -> dict | None:
    d = db.get(Document, doc_id)
    if not d:
        return None
    return {"id": d.id, "filename": d.original_filename, "content_type": d.content_type,
            "url": f"/api/v1/documents/{d.id}/content"}


def _check_own_docs(db, user: User, ids: list[int]) -> None:
    for doc_id in ids:
        d = db.get(Document, doc_id)
        if not d or d.entity_type != "user" or d.entity_id != user.id:
            raise DomainError("Upload the file to your own profile first")


# ------------------------------------------------------------------ profile & verification


class BuyerProfileIn(BaseModel):
    buyer_type: Literal[BUYER_TYPES]
    business_name: str | None = Field(default=None, max_length=150)
    tax_id: str | None = Field(default=None, max_length=30)
    business_registration_number: str | None = Field(default=None, max_length=60)
    contact_phone: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    district: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    pincode: str | None = Field(default=None, pattern=r"^[0-9]{4,10}$")
    billing_address: str | None = Field(default=None, max_length=1000)
    preferred_categories: list[str] = Field(default_factory=list, max_length=20)
    preferred_locations: list[str] = Field(default_factory=list, max_length=20)
    preferred_language: Literal["en", "te", "hi"] | None = None
    purchase_volume_note: str | None = Field(default=None, max_length=300)
    document_ids: list[int] = Field(default_factory=list, max_length=10)

    @field_validator("tax_id")
    @classmethod
    def _gstin(cls, v):
        if not v:
            return None
        import re
        v = v.strip().upper()
        if not re.match(GSTIN, v):
            raise ValueError("Enter a valid 15-character GSTIN")
        return v

    @field_validator("preferred_locations")
    @classmethod
    def _locs(cls, v):
        return [x.strip()[:120] for x in v if x and x.strip()]


def _profile_out(db, user: User, p: BuyerProfile | None, admin: bool = False) -> dict:
    addresses = db.scalar(select(func.count(DeliveryAddress.id)).where(DeliveryAddress.user_id == user.id)) or 0
    base = {"user_id": user.id, "full_name": user.full_name, "email": user.email, "phone": user.phone,
            "exists": p is not None, "is_commercial": bs.is_commercial(p),
            "verification_status": p.verification_status if p else "not_submitted",
            "checklist": bs.checklist(p, addresses), "address_count": addresses}
    if p is None:
        return base
    out = {**base, **{k: getattr(p, k) for k in (
        "buyer_type", "business_name", "tax_id", "business_registration_number", "contact_phone", "city", "district",
        "state", "pincode", "billing_address", "preferred_categories", "preferred_locations", "preferred_language",
        "purchase_volume_note", "document_ids", "status_note", "submitted_at", "verified_at")}}
    out["documents"] = [m for m in (_doc_meta(db, i) for i in p.document_ids or []) if m]
    out["missing_for_review"] = bs.missing_for_review(p) if bs.is_commercial(p) else []
    return out


def _get_profile(db, user_id: int) -> BuyerProfile | None:
    return db.get(BuyerProfile, user_id)


@router.get("/buyer/profile")
def get_profile(db: DB, user: User = Depends(BuyerUser)):
    return _profile_out(db, user, _get_profile(db, user.id))


@router.put("/buyer/profile")
def put_profile(body: BuyerProfileIn, db: DB, user: User = Depends(BuyerUser)):
    commercial = body.buyer_type not in INDIVIDUAL_TYPES
    if commercial and not body.business_name:
        raise DomainError("Business name is required for business buyers")
    _check_own_docs(db, user, body.document_ids)
    cats = bs.category_map(db)
    if any(c not in cats for c in body.preferred_categories) and cats:
        raise DomainError("Choose categories from the list")
    p = _get_profile(db, user.id)
    created = p is None
    if created:
        p = BuyerProfile(user_id=user.id, buyer_type=body.buyer_type, verification_status="not_submitted")
    before = bs.snapshot(p) if not created else None
    data = body.model_dump()
    if not commercial:  # individuals are never asked for business or tax details
        data.update(business_name=None, tax_id=None, business_registration_number=None, document_ids=[])
    for k, v in data.items():
        setattr(p, k, v)
    db.add(p)
    db.flush()
    note = None
    if not created and p.verification_status in ("verified", "pending") and before != bs.snapshot(p):
        if not commercial:
            bs.set_status(db, p, "not_submitted", user.id, "Changed to an individual account")
        elif p.verification_status == "verified":
            bs.set_status(db, p, "pending", user.id, "Business details changed after verification")
            note = "re_review"
    audit.record(db, user_id=user.id, action="buyer.profile.save", entity_type="buyer_profile", entity_id=user.id,
                 after={"buyer_type": p.buyer_type})
    db.commit()
    return {**_profile_out(db, user, p), "notice": note}


@router.post("/buyer/verification/submit")
def submit_verification(db: DB, user: User = Depends(BuyerUser)):
    p = _get_profile(db, user.id)
    if p is None:
        raise DomainError("Save your buyer profile first")
    if not bs.is_commercial(p):
        raise DomainError("Business verification is only for business buyers")
    if p.verification_status not in ("not_submitted", "needs_info", "rejected"):
        raise Conflict("Your business is already under review or verified")
    missing = bs.missing_for_review(p)
    if missing:
        raise DomainError("Add these before submitting: " + ", ".join(missing))
    bs.set_status(db, p, "pending", user.id)
    admin_ids = db.scalars(select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(Role.code == "admin"))
    for admin_id in admin_ids:
        notify(db, admin_id, "verification", "Business buyer to review", p.business_name,
               link="/admin?tab=buyers", dedup_key=f"buyer-review:{p.user_id}:{p.submitted_at.isoformat()}")
    db.commit()
    return _profile_out(db, user, p)


@router.get("/buyer/verification/history")
def verification_history(db: DB, user: User = Depends(BuyerUser)):
    rows = db.scalars(select(BuyerVerificationEvent).where(BuyerVerificationEvent.buyer_user_id == user.id)
                      .order_by(BuyerVerificationEvent.id.desc()))
    return [{"id": e.id, "from_status": e.from_status, "to_status": e.to_status, "note": e.note,
             "created_at": e.created_at} for e in rows]


# ------------------------------------------------------------------ delivery addresses


class AddressIn(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    contact_name: str | None = Field(default=None, max_length=120)
    contact_phone: str | None = Field(default=None, max_length=20)
    line1: str = Field(min_length=3, max_length=250)
    line2: str | None = Field(default=None, max_length=250)
    city: str | None = Field(default=None, max_length=120)
    district: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    pincode: str | None = Field(default=None, pattern=r"^[0-9]{4,10}$")
    instructions: str | None = Field(default=None, max_length=300)
    is_default: bool = False


def _addr_out(a: DeliveryAddress) -> dict:
    return {**{k: getattr(a, k) for k in ("id", "label", "contact_name", "contact_phone", "line1", "line2", "city",
                                          "district", "state", "pincode", "instructions", "is_default")},
            "formatted": a.formatted()}


def _own_address(db, user: User, address_id: int) -> DeliveryAddress:
    a = db.get(DeliveryAddress, address_id)
    if not a or a.user_id != user.id:
        raise NotFound("Address not found")
    return a


def _make_default(db, user: User, a: DeliveryAddress) -> None:
    for other in db.scalars(select(DeliveryAddress).where(DeliveryAddress.user_id == user.id,
                                                          DeliveryAddress.is_default.is_(True),
                                                          DeliveryAddress.id != a.id)):
        other.is_default = False
    db.flush()
    a.is_default = True


@router.get("/buyer/addresses")
def list_addresses(db: DB, user: User = Depends(BuyerUser)):
    rows = db.scalars(select(DeliveryAddress).where(DeliveryAddress.user_id == user.id)
                      .order_by(DeliveryAddress.is_default.desc(), DeliveryAddress.id))
    return [_addr_out(a) for a in rows]


@router.post("/buyer/addresses", status_code=201)
def add_address(body: AddressIn, db: DB, user: User = Depends(BuyerUser)):
    if (db.scalar(select(func.count(DeliveryAddress.id)).where(DeliveryAddress.user_id == user.id)) or 0) >= 20:
        raise DomainError("You can keep up to 20 addresses")
    first = not db.scalar(select(DeliveryAddress.id).where(DeliveryAddress.user_id == user.id).limit(1))
    a = DeliveryAddress(user_id=user.id, **body.model_dump(exclude={"is_default"}), is_default=False)
    db.add(a)
    db.flush()
    if body.is_default or first:
        _make_default(db, user, a)
    db.commit()
    return _addr_out(a)


@router.patch("/buyer/addresses/{address_id}")
def update_address(address_id: int, body: AddressIn, db: DB, user: User = Depends(BuyerUser)):
    a = _own_address(db, user, address_id)
    for k, v in body.model_dump(exclude={"is_default"}).items():
        setattr(a, k, v)
    if body.is_default:
        _make_default(db, user, a)
    db.commit()
    return _addr_out(a)


@router.delete("/buyer/addresses/{address_id}", status_code=204)
def delete_address(address_id: int, db: DB, user: User = Depends(BuyerUser)):
    a = _own_address(db, user, address_id)
    was_default = a.is_default
    db.delete(a)
    db.flush()
    if was_default:
        nxt = db.scalar(select(DeliveryAddress).where(DeliveryAddress.user_id == user.id).order_by(DeliveryAddress.id))
        if nxt:
            nxt.is_default = True
    db.commit()


# ------------------------------------------------------------------ categories & search


@router.get("/market/categories")
def categories(db: DB):
    tree = bs.category_tree(db)
    counts = dict(db.execute(select(Listing.category, func.count(Listing.id)).where(
        Listing.status == "active", Listing.quantity_available > 0).group_by(Listing.category)).all())
    sub_counts = dict(db.execute(select(Listing.subcategory, func.count(Listing.id)).where(
        Listing.status == "active", Listing.quantity_available > 0, Listing.subcategory.isnot(None))
        .group_by(Listing.subcategory)).all())
    for node in tree:
        node["active_listings"] = counts.get(node["code"], 0)
        for child in node["children"]:
            child["active_listings"] = sub_counts.get(child["code"], 0)
    return tree


def _optional_user(request: Request, db) -> User | None:
    """Search is public; when a valid token is sent we add 'saved' flags and hide the user's own listings."""
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    try:
        from fastapi.security import HTTPAuthorizationCredentials
        from app.api.deps import get_current_user
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=auth.split(" ", 1)[1].strip())
        return get_current_user(db, creds, request)
    except Exception:
        return None


def _parse_attrs(request: Request) -> tuple[dict, dict]:
    attrs, ranges = {}, {}
    for k, v in request.query_params.items():
        if not v:
            continue
        if k.startswith("a_"):
            attrs[k[2:]] = v
        elif k.startswith("amin_") or k.startswith("amax_"):
            key = k[5:]
            lo, hi = ranges.get(key, (None, None))
            try:
                num = Decimal(v)
            except Exception:
                raise DomainError("Filter values must be numbers")
            ranges[key] = (num, hi) if k.startswith("amin_") else (lo, num)
    return attrs, ranges


@router.get("/market/search")
def market_search(request: Request, db: DB, q: str | None = Query(None, max_length=80),
                  category: str | None = None, subcategory: str | None = None, state: str | None = None,
                  district: str | None = None, audience: Literal["household", "business"] | None = None,
                  min_price: Decimal | None = Query(None, ge=0), max_price: Decimal | None = Query(None, ge=0),
                  min_qty: Decimal | None = Query(None, ge=0), max_moq: Decimal | None = Query(None, ge=0),
                  delivery: bool | None = None, pickup: bool | None = None, verified: bool | None = None,
                  seller_id: int | None = None, sort: Literal[bs.SORTS] = "relevance",
                  limit: int = Query(24, ge=1, le=60), offset: int = Query(0, ge=0)):
    """Paged, server-side search. Only active, in-stock listings are returned; restricted products are flagged."""
    user = _optional_user(request, db)
    attrs, ranges = _parse_attrs(request)
    stmt, order = bs.search_stmt(
        db, q=q, category=category, subcategory=subcategory, state=state, district=district, audience=audience,
        min_price=min_price, max_price=max_price, min_qty=min_qty, max_moq=max_moq, delivery=delivery, pickup=pickup,
        verified=verified, seller_id=seller_id, attrs=attrs, attr_ranges=ranges, sort=sort)
    total = bs.count(db, stmt)
    cats = bs.category_map(db)
    rows = db.scalars(stmt.order_by(*order).limit(limit).offset(offset)).all()
    saved = set()
    if user and rows:
        saved = set(db.scalars(select(SavedListing.listing_id).where(
            SavedListing.user_id == user.id, SavedListing.listing_id.in_([r.id for r in rows]))))
    items = []
    for r in rows:
        o = _listing_out(db, r, cats=cats).model_dump()
        o["saved"] = r.id in saved
        o["mine"] = bool(user and r.seller_id == user.id)
        items.append(o)
    return {"items": items, "total": total, "limit": limit, "offset": offset,
            "has_more": offset + len(items) < total}


@router.get("/market/suggest")
def suggest(db: DB, q: str = Query(..., min_length=2, max_length=60)):
    like = f"%{q.strip()}%"
    titles = db.scalars(select(Listing.title).where(
        Listing.status == "active", Listing.quantity_available > 0, Listing.title.ilike(like)).distinct()
        .limit(6)).all()
    cats = db.scalars(select(MarketCategory).where(MarketCategory.is_active.is_(True),
                                                   MarketCategory.name.ilike(like)).limit(5)).all()
    sellers = db.execute(select(SellerProfile.user_id, SellerProfile.business_name).where(
        SellerProfile.business_name.ilike(like)).limit(4)).all()
    return {"products": list(titles),
            "categories": [{"code": c.code, "name": c.name, "parent_code": c.parent_code} for c in cats],
            "sellers": [{"seller_id": s, "business_name": n} for s, n in sellers]}


@router.post("/buyer/views/{listing_id}", status_code=204)
def record_view(listing_id: int, db: DB, user: User = Depends(BuyerUser)):
    l = db.get(Listing, listing_id)
    if not l or l.status in ("removed", "draft") or l.seller_id == user.id:
        return
    v = db.scalar(select(ListingView).where(ListingView.user_id == user.id, ListingView.listing_id == listing_id))
    if v:
        v.viewed_at = utcnow()
    else:
        db.add(ListingView(user_id=user.id, listing_id=listing_id))
    db.commit()


# ------------------------------------------------------------------ suppliers


def _supplier_card(db, sp: SellerProfile, active: int, cats: list[str], delivers: bool, saved: bool) -> dict:
    return {"seller_id": sp.user_id, "business_name": sp.business_name, "seller_type": sp.seller_type,
            "description": sp.description, "district": sp.district, "state": sp.state,
            "badges": trust_badges(db, sp.user_id), "rating": seller_rating(db, sp.user_id),
            "active_listings": active, "categories": cats, "delivers": delivers, "saved": saved}


@router.get("/market/suppliers")
def suppliers(request: Request, db: DB, q: str | None = Query(None, max_length=80), category: str | None = None,
              state: str | None = None, district: str | None = None, verified: bool | None = None,
              delivery: bool | None = None, seller_type: str | None = None,
              limit: int = Query(24, ge=1, le=60), offset: int = Query(0, ge=0)):
    """Public supplier discovery from seller profiles. Only public business details; never private contacts."""
    user = _optional_user(request, db)
    live = (select(Listing.seller_id, func.count(Listing.id).label("n"),
                   func.array_agg(distinct(Listing.category)).label("cats"),
                   func.bool_or(Listing.allows_delivery).label("delivers"))
            .where(Listing.status == "active", Listing.quantity_available > 0))
    if category:
        live = live.where(Listing.category == category)
    live = live.group_by(Listing.seller_id).subquery()
    stmt = select(SellerProfile, live.c.n, live.c.cats, live.c.delivers).outerjoin(
        live, live.c.seller_id == SellerProfile.user_id)
    if category:
        stmt = stmt.where(live.c.n > 0)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(SellerProfile.business_name.ilike(like), SellerProfile.description.ilike(like),
                              SellerProfile.district.ilike(like)))
    if state:
        stmt = stmt.where(SellerProfile.state.ilike(state.strip()))
    if district:
        stmt = stmt.where(SellerProfile.district.ilike(district.strip()))
    if seller_type:
        stmt = stmt.where(SellerProfile.seller_type == seller_type)
    if verified:
        stmt = stmt.where(SellerProfile.user_id.in_(bs.verified_seller_ids_subq()))
    if delivery:
        stmt = stmt.where(live.c.delivers.is_(True))
    if user:
        stmt = stmt.where(SellerProfile.user_id != user.id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(func.coalesce(live.c.n, 0).desc(), SellerProfile.business_name)
                      .limit(limit).offset(offset)).all()
    saved = set()
    if user and rows:
        saved = set(db.scalars(select(SavedSeller.seller_id).where(
            SavedSeller.user_id == user.id, SavedSeller.seller_id.in_([r[0].user_id for r in rows]))))
    items = [_supplier_card(db, sp, n or 0, sorted(c for c in (cats or []) if c), bool(dl), sp.user_id in saved)
             for sp, n, cats, dl in rows]
    return {"items": items, "total": total, "has_more": offset + len(items) < total}


@router.get("/market/suppliers/{seller_id}")
def supplier_detail(seller_id: int, request: Request, db: DB):
    sp = db.get(SellerProfile, seller_id)
    if not sp:
        raise NotFound("Supplier not found")
    user = _optional_user(request, db)
    stmt, order = bs.search_stmt(db, seller_id=seller_id, sort="newest")
    cats = bs.category_map(db)
    listings = [_listing_out(db, l, cats=cats).model_dump() for l in db.scalars(stmt.order_by(*order).limit(48))]
    from app.api.v1.marketplace import seller_public
    public = seller_public(seller_id, db)
    saved = bool(user and db.scalar(select(SavedSeller.id).where(SavedSeller.user_id == user.id,
                                                                SavedSeller.seller_id == seller_id)))
    delivers = any(l["allows_delivery"] for l in listings)
    return {**public, "listings": listings, "active_listings": len(listings),
            "categories": sorted({l["category"] for l in listings}), "delivers": delivers, "saved": saved,
            "member_since": sp.created_at}


# ------------------------------------------------------------------ saved items & alerts


@router.get("/buyer/saved/listings")
def saved_listings(db: DB, user: User = Depends(BuyerUser)):
    rows = db.execute(select(SavedListing, Listing).join(Listing, Listing.id == SavedListing.listing_id)
                      .where(SavedListing.user_id == user.id).order_by(SavedListing.id.desc())).all()
    cats = bs.category_map(db)
    out = []
    for s, l in rows:
        o = _listing_out(db, l, cats=cats).model_dump()
        o["saved"] = True
        o["available"] = l.status == "active" and l.quantity_available > 0
        o["saved_at"] = s.created_at
        out.append(o)
    return out


@router.put("/buyer/saved/listings/{listing_id}", status_code=204)
def save_listing(listing_id: int, db: DB, user: User = Depends(BuyerUser)):
    l = db.get(Listing, listing_id)
    if not l or l.status in ("removed", "draft"):
        raise NotFound("Listing not found")
    if not db.scalar(select(SavedListing.id).where(SavedListing.user_id == user.id,
                                                   SavedListing.listing_id == listing_id)):
        db.add(SavedListing(user_id=user.id, listing_id=listing_id))
        db.commit()


@router.delete("/buyer/saved/listings/{listing_id}", status_code=204)
def unsave_listing(listing_id: int, db: DB, user: User = Depends(BuyerUser)):
    s = db.scalar(select(SavedListing).where(SavedListing.user_id == user.id, SavedListing.listing_id == listing_id))
    if s:
        db.delete(s)
        db.commit()


@router.get("/buyer/saved/suppliers")
def saved_suppliers(db: DB, user: User = Depends(BuyerUser)):
    rows = db.execute(select(SavedSeller, SellerProfile).join(SellerProfile, SellerProfile.user_id == SavedSeller.seller_id)
                      .where(SavedSeller.user_id == user.id).order_by(SavedSeller.id.desc())).all()
    out = []
    for s, sp in rows:
        n = db.scalar(select(func.count(Listing.id)).where(Listing.seller_id == sp.user_id, Listing.status == "active",
                                                           Listing.quantity_available > 0)) or 0
        out.append(_supplier_card(db, sp, n, [], False, True))
    return out


@router.put("/buyer/saved/suppliers/{seller_id}", status_code=204)
def save_supplier(seller_id: int, db: DB, user: User = Depends(BuyerUser)):
    if not db.get(SellerProfile, seller_id) or seller_id == user.id:
        raise NotFound("Supplier not found")
    if not db.scalar(select(SavedSeller.id).where(SavedSeller.user_id == user.id, SavedSeller.seller_id == seller_id)):
        db.add(SavedSeller(user_id=user.id, seller_id=seller_id))
        db.commit()


@router.delete("/buyer/saved/suppliers/{seller_id}", status_code=204)
def unsave_supplier(seller_id: int, db: DB, user: User = Depends(BuyerUser)):
    s = db.scalar(select(SavedSeller).where(SavedSeller.user_id == user.id, SavedSeller.seller_id == seller_id))
    if s:
        db.delete(s)
        db.commit()


@router.get("/buyer/recent")
def recently_viewed(db: DB, user: User = Depends(BuyerUser), limit: int = Query(12, le=30)):
    rows = db.execute(select(ListingView, Listing).join(Listing, Listing.id == ListingView.listing_id)
                      .where(ListingView.user_id == user.id, Listing.status.notin_(("removed", "draft")))
                      .order_by(ListingView.viewed_at.desc()).limit(limit)).all()
    cats = bs.category_map(db)
    return [{**_listing_out(db, l, cats=cats).model_dump(), "viewed_at": v.viewed_at,
             "available": l.status == "active" and l.quantity_available > 0} for v, l in rows]


class SavedSearchIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    query: dict
    notify: bool = True


def _clean_query(q: dict) -> dict:
    clean = {k: str(v)[:80] for k, v in q.items() if k in bs.ALERT_KEYS and v not in (None, "", False)}
    if not clean:
        raise DomainError("Add at least one search word or filter")
    if "max_price" in clean:
        try:
            Decimal(clean["max_price"])
        except Exception:
            raise DomainError("Maximum price must be a number")
    return clean


def _ss_out(s: SavedSearch) -> dict:
    return {"id": s.id, "name": s.name, "query": s.query, "notify": s.notify, "last_notified_at": s.last_notified_at,
            "created_at": s.created_at}


@router.get("/buyer/saved-searches")
def list_saved_searches(db: DB, user: User = Depends(BuyerUser)):
    return [_ss_out(s) for s in db.scalars(select(SavedSearch).where(SavedSearch.user_id == user.id)
                                           .order_by(SavedSearch.id.desc()))]


@router.post("/buyer/saved-searches", status_code=201)
def create_saved_search(body: SavedSearchIn, db: DB, user: User = Depends(BuyerUser)):
    if (db.scalar(select(func.count(SavedSearch.id)).where(SavedSearch.user_id == user.id)) or 0) >= 25:
        raise DomainError("You can keep up to 25 saved searches")
    s = SavedSearch(user_id=user.id, name=body.name.strip(), query=_clean_query(body.query), notify=body.notify)
    db.add(s)
    db.commit()
    return _ss_out(s)


class SavedSearchPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    notify: bool | None = None


@router.patch("/buyer/saved-searches/{search_id}")
def update_saved_search(search_id: int, body: SavedSearchPatch, db: DB, user: User = Depends(BuyerUser)):
    s = db.get(SavedSearch, search_id)
    if not s or s.user_id != user.id:
        raise NotFound("Saved search not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(s, k, v)
    db.commit()
    return _ss_out(s)


@router.delete("/buyer/saved-searches/{search_id}", status_code=204)
def delete_saved_search(search_id: int, db: DB, user: User = Depends(BuyerUser)):
    s = db.get(SavedSearch, search_id)
    if not s or s.user_id != user.id:
        raise NotFound("Saved search not found")
    db.delete(s)
    db.commit()


# ------------------------------------------------------------------ cart


def _cart_out(db, user: User) -> dict:
    cats = bs.category_map(db)
    rows = db.execute(select(CartItem, Listing).outerjoin(Listing, Listing.id == CartItem.listing_id)
                      .where(CartItem.user_id == user.id).order_by(CartItem.id)).all()
    groups: dict[int, dict] = {}
    later = []
    problems_total = 0
    for item, l in rows:
        problems = bs.cart_line_problems(cats, item, l, user.id)
        price = Decimal(l.price_per_unit)
        line = {
            "listing_id": item.listing_id, "title": l.title, "unit": l.unit, "category": l.category,
            "quantity": str(item.quantity), "price_per_unit": str(price), "price_when_added": str(item.price_when_added),
            "price_changed": price != Decimal(item.price_when_added),
            "line_total": str(bs.line_total(item.quantity, price)),
            "min_order_qty": str(l.min_order_qty), "quantity_available": str(l.quantity_available),
            "allows_delivery": l.allows_delivery, "allows_pickup": l.allows_pickup,
            "delivery_fee": str(l.delivery_fee), "problems": problems, "seller_id": l.seller_id,
        }
        if item.saved_for_later:
            later.append(line)
            continue
        problems_total += len(problems)
        g = groups.get(l.seller_id)
        if g is None:
            sp = db.get(SellerProfile, l.seller_id)
            g = groups[l.seller_id] = {"seller_id": l.seller_id, "seller_name": sp.business_name if sp else None,
                                       "items": [], "subtotal": Decimal(0)}
        g["items"].append(line)
        g["subtotal"] += Decimal(line["line_total"])
    out_groups = []
    for g in groups.values():
        items = g["items"]
        can_deliver = all(i["allows_delivery"] for i in items)
        can_pickup = all(i["allows_pickup"] for i in items)
        fee = max((Decimal(i["delivery_fee"]) for i in items), default=Decimal(0)) if can_deliver else None
        out_groups.append({**g, "subtotal": str(g["subtotal"]), "can_deliver": can_deliver, "can_pickup": can_pickup,
                           "delivery_fee": str(fee) if fee is not None else None,
                           "total_with_delivery": str(g["subtotal"] + fee) if fee is not None else None,
                           "ok": not any(i["problems"] for i in items) and (can_deliver or can_pickup)})
    return {"groups": out_groups, "saved_for_later": later,
            "count": sum(len(g["items"]) for g in out_groups), "problems": problems_total}


class CartItemIn(BaseModel):
    listing_id: int
    quantity: Decimal = Field(gt=0, max_digits=14, decimal_places=3)
    saved_for_later: bool | None = None


def _put_cart_line(db, user: User, listing_id: int, qty: Decimal, saved_for_later: bool | None) -> None:
    l = db.get(Listing, listing_id)
    if not l or l.status not in ("active", "sold_out"):
        raise NotFound("This listing is not available")
    if l.seller_id == user.id:
        raise DomainError("You cannot buy your own listing")
    if bs.is_restricted(bs.category_map(db), l.category, l.subcategory):
        raise DomainError("This is a regulated product and can't be bought through checkout")
    item = db.scalar(select(CartItem).where(CartItem.user_id == user.id, CartItem.listing_id == listing_id))
    if item is None:
        if (db.scalar(select(func.count(CartItem.id)).where(CartItem.user_id == user.id)) or 0) >= 50:
            raise DomainError("Your cart is full (50 lines)")
        item = CartItem(user_id=user.id, listing_id=listing_id, price_when_added=l.price_per_unit, quantity=qty,
                        saved_for_later=bool(saved_for_later))
        db.add(item)
    else:
        item.quantity = qty
        if saved_for_later is not None:
            item.saved_for_later = saved_for_later


@router.get("/buyer/cart")
def get_cart(db: DB, user: User = Depends(BuyerUser)):
    return _cart_out(db, user)


@router.put("/buyer/cart/items")
def put_cart_item(body: CartItemIn, db: DB, user: User = Depends(BuyerUser)):
    _put_cart_line(db, user, body.listing_id, body.quantity, body.saved_for_later)
    db.commit()
    return _cart_out(db, user)


@router.post("/buyer/cart/items/{listing_id}/reprice")
def accept_new_price(listing_id: int, db: DB, user: User = Depends(BuyerUser)):
    """The buyer has seen the current price; stop flagging the change."""
    item = db.scalar(select(CartItem).where(CartItem.user_id == user.id, CartItem.listing_id == listing_id))
    l = db.get(Listing, listing_id)
    if not item or not l:
        raise NotFound("Not in your cart")
    item.price_when_added = l.price_per_unit
    db.commit()
    return _cart_out(db, user)


@router.delete("/buyer/cart/items/{listing_id}")
def delete_cart_item(listing_id: int, db: DB, user: User = Depends(BuyerUser)):
    item = db.scalar(select(CartItem).where(CartItem.user_id == user.id, CartItem.listing_id == listing_id))
    if item:
        db.delete(item)
        db.commit()
    return _cart_out(db, user)


class CartImportIn(BaseModel):
    items: list[CartItemIn] = Field(max_length=50)


@router.post("/buyer/cart/import")
def import_cart(body: CartImportIn, db: DB, user: User = Depends(BuyerUser)):
    """Move a cart kept on this device into the account. Lines that can't be added are skipped and reported."""
    skipped = []
    for i in body.items:
        try:
            with db.begin_nested():
                exists = db.scalar(select(CartItem.id).where(CartItem.user_id == user.id,
                                                             CartItem.listing_id == i.listing_id))
                if not exists:
                    _put_cart_line(db, user, i.listing_id, i.quantity, False)
        except (DomainError, NotFound):
            skipped.append(i.listing_id)
    db.commit()
    return {**_cart_out(db, user), "skipped": skipped}


# ------------------------------------------------------------------ dashboard


@router.get("/buyer/dashboard")
def dashboard(db: DB, user: User = Depends(BuyerUser)):
    p = _get_profile(db, user.id)
    cats = bs.category_map(db)
    now = utcnow()
    month_start = datetime(now.year, now.month, 1, tzinfo=now.tzinfo)
    orders = select(Order).where(Order.buyer_id == user.id)
    active_orders = db.scalar(select(func.count(Order.id)).where(Order.buyer_id == user.id,
                                                                 Order.status.in_(ACTIVE_ORDER))) or 0
    upcoming = db.scalars(orders.where(Order.status.in_(UPCOMING_DELIVERY)).order_by(Order.created_at)).all()
    completed = db.scalar(select(func.count(Order.id)).where(Order.buyer_id == user.id,
                                                             Order.status == "COMPLETED")) or 0
    # Spend = completed purchases recorded in the ledger this month (not orders still in progress).
    month_spend = db.scalar(select(func.coalesce(func.sum(Transaction.line_total), 0)).where(
        Transaction.buyer_id == user.id, Transaction.completed_at >= month_start)) or Decimal(0)
    outstanding = db.scalar(select(func.coalesce(func.sum(Order.total), 0)).where(
        Order.buyer_id == user.id, Order.payment_status.in_(OPEN_PAYMENT),
        Order.status.notin_(CLOSED_ORDER))) or Decimal(0)
    suppliers_used = db.scalar(select(func.count(distinct(Order.seller_id))).where(
        Order.buyer_id == user.id, Order.status.notin_(CLOSED_ORDER))) or 0
    saved_products = db.scalar(select(func.count(SavedListing.id)).where(SavedListing.user_id == user.id)) or 0
    saved_suppliers = db.scalar(select(func.count(SavedSeller.id)).where(SavedSeller.user_id == user.id)) or 0
    alerts = db.scalar(select(func.count(SavedSearch.id)).where(SavedSearch.user_id == user.id,
                                                               SavedSearch.notify.is_(True))) or 0
    cart_lines = db.scalar(select(func.count(CartItem.id)).where(CartItem.user_id == user.id,
                                                                CartItem.saved_for_later.is_(False))) or 0
    total_orders = db.scalar(select(func.count(Order.id)).where(Order.buyer_id == user.id)) or 0

    # Things waiting for the buyer
    actions = []
    for o in db.scalars(orders.where(Order.status == "DELIVERED").order_by(Order.updated_at.desc()).limit(5)):
        actions.append({"kind": "confirm_delivery", "order_id": o.id, "order_number": o.order_number,
                        "total": str(o.total), "at": o.updated_at})
    for o in db.scalars(orders.where(Order.payment_status.in_(("unpaid", "failed")),
                                     Order.status.in_(("ACCEPTED", "PREPARING", "READY", "OUT_FOR_DELIVERY")))
                        .order_by(Order.created_at).limit(5)):
        actions.append({"kind": "payment_due", "order_id": o.id, "order_number": o.order_number,
                        "total": str(o.total), "at": o.created_at})
    pending_payment_refs = db.scalar(select(func.count(PaymentReference.id)).where(
        PaymentReference.payer_id == user.id, PaymentReference.status == "pending")) or 0

    def cards(stmt, n):
        return [_listing_out(db, l, cats=cats).model_dump() for l in db.scalars(stmt.limit(n))]

    recent_stmt, order = bs.search_stmt(db, sort="newest", exclude_seller=user.id)
    recently_added = cards(recent_stmt.order_by(*order), 8)
    recommended, rec_basis = [], []
    if p and (p.preferred_categories or p.preferred_locations or p.state):
        stmt, order = bs.search_stmt(db, sort="newest", exclude_seller=user.id)
        top = [c for c in (p.preferred_categories or []) if c in cats and not cats[c].parent_code]
        subs = [c for c in (p.preferred_categories or []) if c in cats and cats[c].parent_code]
        conds = []
        if top:
            conds.append(Listing.category.in_(top))
            rec_basis.append("categories")
        if subs:
            conds.append(Listing.subcategory.in_(subs))
            if "categories" not in rec_basis:
                rec_basis.append("categories")
        if conds:
            stmt = stmt.where(or_(*conds))
        locs = [x.lower() for x in (p.preferred_locations or [])] or ([p.state.lower()] if p.state else [])
        if locs:
            stmt = stmt.where(or_(func.lower(Listing.district).in_(locs), func.lower(Listing.state).in_(locs)))
            rec_basis.append("locations")
        recommended = cards(stmt.order_by(*order), 8)
    viewed = db.execute(select(ListingView, Listing).join(Listing, Listing.id == ListingView.listing_id)
                        .where(ListingView.user_id == user.id, Listing.status == "active",
                               Listing.quantity_available > 0)
                        .order_by(ListingView.viewed_at.desc()).limit(8)).all()
    addresses = db.scalar(select(func.count(DeliveryAddress.id)).where(DeliveryAddress.user_id == user.id)) or 0
    marketplace_listings = db.scalar(select(func.count(Listing.id)).where(
        Listing.status == "active", Listing.quantity_available > 0, Listing.seller_id != user.id)) or 0
    return {
        "generated_at": now,
        "profile": {"exists": p is not None, "buyer_type": p.buyer_type if p else None,
                    "is_commercial": bs.is_commercial(p), "business_name": p.business_name if p else None,
                    "verification_status": p.verification_status if p else "not_submitted",
                    "checklist": bs.checklist(p, addresses)},
        "is_new": total_orders == 0,
        "marketplace_listings": marketplace_listings,
        "metrics": {
            "active_orders": active_orders, "upcoming_deliveries": len(upcoming), "completed_purchases": completed,
            "month_spend": str(Decimal(month_spend).quantize(bs.CENT)),
            "outstanding_payments": str(Decimal(outstanding).quantize(bs.CENT)),
            "suppliers_used": suppliers_used, "saved_products": saved_products, "saved_suppliers": saved_suppliers,
            "alerts": alerts, "cart_lines": cart_lines, "payments_awaiting_provider": pending_payment_refs,
        },
        "upcoming": [{"order_id": o.id, "order_number": o.order_number, "status": o.status,
                      "fulfillment": o.fulfillment, "total": str(o.total), "placed_at": o.created_at}
                     for o in upcoming[:6]],
        "actions": actions,
        "recently_added": recently_added,
        "recommended": recommended, "recommended_basis": rec_basis,
        "recently_viewed": [_listing_out(db, l, cats=cats).model_dump() for _, l in viewed],
    }


# ------------------------------------------------------------------ admin: buyer verification

ALLOWED = {"pending": ("verified", "needs_info", "rejected"), "verified": ("suspended",), "suspended": ("verified",)}


class BuyerDecisionIn(BaseModel):
    decision: Literal["verified", "needs_info", "rejected", "suspended"]
    note: str = Field(min_length=3, max_length=1000)
    evidence: str | None = Field(default=None, max_length=2000)


def _admin_row(db, p: BuyerProfile) -> dict:
    u = db.get(User, p.user_id)
    return {"user_id": p.user_id, "full_name": u.full_name if u else None, "business_name": p.business_name,
            "buyer_type": p.buyer_type, "tax_id": p.tax_id, "district": p.district, "state": p.state,
            "verification_status": p.verification_status, "submitted_at": p.submitted_at}


@router.get("/admin/buyers")
def admin_buyers(admin: AdminUser, db: DB, status: str = "pending"):
    stmt = select(BuyerProfile).where(BuyerProfile.buyer_type.notin_(INDIVIDUAL_TYPES))
    if status != "all":
        stmt = stmt.where(BuyerProfile.verification_status == status)
    return [_admin_row(db, p) for p in db.scalars(stmt.order_by(BuyerProfile.submitted_at.desc().nullslast()))]


@router.get("/admin/buyers/{user_id}")
def admin_buyer_detail(user_id: int, admin: AdminUser, db: DB):
    p = _get_profile(db, user_id)
    if p is None:
        raise NotFound("Buyer not found")
    u = db.get(User, user_id)
    hist = db.scalars(select(BuyerVerificationEvent).where(BuyerVerificationEvent.buyer_user_id == user_id)
                      .order_by(BuyerVerificationEvent.id.desc()))
    return {**_profile_out(db, u, p, admin=True), "allowed": list(ALLOWED.get(p.verification_status, ())),
            "history": [{"id": e.id, "from_status": e.from_status, "to_status": e.to_status, "note": e.note,
                         "evidence": e.evidence, "created_at": e.created_at} for e in hist]}


@router.post("/admin/buyers/{user_id}/decide")
def admin_buyer_decide(user_id: int, body: BuyerDecisionIn, admin: AdminUser, db: DB):
    p = _get_profile(db, user_id)
    if p is None or not bs.is_commercial(p):
        raise NotFound("Business buyer not found")
    if body.decision not in ALLOWED.get(p.verification_status, ()):
        raise Conflict(f"Can't change '{p.verification_status}' to '{body.decision}'")
    if body.decision == "verified" and len((body.evidence or "").strip()) < 10:
        raise DomainError("Write down what you checked before verifying")
    bs.set_status(db, p, body.decision, admin.id, body.note, body.evidence)
    audit.record(db, user_id=admin.id, action=f"buyer.verification.{body.decision}", entity_type="buyer_profile",
                 entity_id=user_id, after={"status": body.decision})
    notify(db, user_id, "verification", "Business verification update", body.note, link="/buyer/profile")
    db.commit()
    return admin_buyer_detail(user_id, admin, db)


# ------------------------------------------------------------------ admin: categories


class CategoryIn(BaseModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")
    parent_code: str
    name: str = Field(min_length=2, max_length=80)
    sort_order: int = 0


class CategoryPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    sort_order: int | None = None
    is_active: bool | None = None
    restricted: bool | None = None
    restriction_note: str | None = Field(default=None, max_length=500)
    attributes: list[dict] | None = None

    @field_validator("attributes")
    @classmethod
    def _attrs(cls, v):
        if v is None:
            return v
        import re
        seen = set()
        for a in v:
            if not re.match(r"^[a-z][a-z0-9_]{0,30}$", str(a.get("key", ""))) or a["key"] in seen:
                raise ValueError("Each attribute needs a unique lowercase key")
            seen.add(a["key"])
            if a.get("type") not in ("text", "number", "select") or not a.get("label"):
                raise ValueError("Each attribute needs a label and a type (text, number or select)")
            if a["type"] == "select" and not a.get("options"):
                raise ValueError("Select attributes need options")
        return v


@router.get("/admin/market-categories")
def admin_categories(admin: AdminUser, db: DB):
    return bs.category_tree(db, include_inactive=True)


@router.post("/admin/market-categories", status_code=201)
def admin_add_category(body: CategoryIn, admin: AdminUser, db: DB):
    parent = db.get(MarketCategory, body.parent_code)
    if parent is None or parent.parent_code is not None:
        raise DomainError("New categories are added under an existing top-level category")
    code = f"{parent.code}.{body.code}"
    if db.get(MarketCategory, code):
        raise Conflict("That subcategory already exists")
    c = MarketCategory(code=code, parent_code=parent.code, name=body.name, sort_order=body.sort_order, attributes=[])
    db.add(c)
    audit.record(db, user_id=admin.id, action="market.category.create", entity_type="market_category", entity_id=0,
                 after={"code": code, "name": body.name})
    db.commit()
    return bs.category_tree(db, include_inactive=True)


@router.patch("/admin/market-categories/{code}")
def admin_update_category(code: str, body: CategoryPatch, admin: AdminUser, db: DB):
    c = db.get(MarketCategory, code)
    if c is None:
        raise NotFound("Category not found")
    changes = body.model_dump(exclude_unset=True)
    if "attributes" in changes and c.parent_code is not None:
        raise DomainError("Attributes are set on the top-level category")
    for k, v in changes.items():
        setattr(c, k, v)
    audit.record(db, user_id=admin.id, action="market.category.update", entity_type="market_category", entity_id=0,
                 after={"code": code, **{k: v for k, v in changes.items() if k != "attributes"}})
    db.commit()
    return bs.category_tree(db, include_inactive=True)


