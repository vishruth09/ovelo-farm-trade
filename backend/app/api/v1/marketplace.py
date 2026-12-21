"""Marketplace: profiles, products, listings, search, orders, payments, reviews, disputes, ledger, verification."""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select

from app.api.deps import DB, CurrentUser, forbid_while_switched, is_admin, require_permission
from app.core.config import settings
from app.core.errors import Conflict, DomainError, Forbidden, NotFound
from app.core.security import utcnow
from app.models import (
    BuyerProfile, CartItem, DeliveryAddress, Dispute, Listing, Order, PaymentEvent, PaymentReference, Product, Review, SellerProfile, Transaction,
    User, Verification,
)
from app.models.buyer import BUYER_TYPES, INDIVIDUAL_TYPES
from app.models.marketplace import PRODUCT_CATEGORIES, UNITS
from app.services import buyer as bs
from app.schemas.common import ORM, Dec
from app.services import audit
from app.services.orders import (
    DELIVERY_STATUS, actor_role, allowed_next, apply_payment_status, latest_payment, place_order, transition,
)
from app.services.payments import AVAILABLE_PROVIDERS, SandboxProvider, get_payment_provider

router = APIRouter(tags=["marketplace"])
SellerUser = require_permission("market.sell")
BuyerUser = require_permission("market.buy")


# ------------------------------------------------------------------ trust helpers


def trust_badges(db, user_id: int) -> list[str]:
    """Only approved, unexpired verification records produce badges. Never inferred."""
    now = utcnow()
    rows = db.scalars(select(Verification.verification_type).where(
        Verification.user_id == user_id, Verification.status == "approved",
        or_(Verification.expires_at.is_(None), Verification.expires_at > now))).all()
    return sorted(set(rows))


def seller_rating(db, seller_id: int) -> dict:
    avg, n = db.execute(select(func.avg(Review.overall), func.count(Review.id)).where(
        Review.seller_id == seller_id, Review.status == "visible")).one()
    completed = db.scalar(select(func.count(Order.id)).where(Order.seller_id == seller_id,
                                                             Order.status == "COMPLETED")) or 0
    return {"average": str(round(Decimal(avg), 2)) if avg is not None else None, "reviews": n,
            "completed_orders": completed}


# ------------------------------------------------------------------ profiles


class SellerProfileIO(ORM):
    business_name: str = Field(min_length=2, max_length=150)
    seller_type: Literal["farmer", "supplier", "trader", "company"]
    description: str | None = None
    farm_id: int | None = None
    district: str | None = None
    state: str | None = None
    pincode: str | None = Field(default=None, pattern=r"^[0-9]{4,10}$")


class BuyerProfileIO(ORM):
    buyer_type: Literal[BUYER_TYPES]
    business_name: str | None = None
    tax_id: str | None = Field(default=None, max_length=30)
    default_address: str | None = None
    district: str | None = None
    state: str | None = None
    pincode: str | None = Field(default=None, pattern=r"^[0-9]{4,10}$")


@router.get("/marketplace/seller-profile", response_model=SellerProfileIO | None)
def get_seller_profile(db: DB, user: User = Depends(SellerUser)):
    return db.get(SellerProfile, user.id)


@router.put("/marketplace/seller-profile", response_model=SellerProfileIO)
def put_seller_profile(body: SellerProfileIO, db: DB, user: User = Depends(SellerUser)):
    if body.farm_id:
        from app.api.deps import resolve_farm_access
        resolve_farm_access(db, user, body.farm_id).require("owner")
    p = db.get(SellerProfile, user.id) or SellerProfile(user_id=user.id)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    db.add(p)
    db.commit()
    return p


@router.get("/marketplace/buyer-profile", response_model=BuyerProfileIO | None)
def get_buyer_profile(db: DB, user: User = Depends(BuyerUser)):
    return db.get(BuyerProfile, user.id)


@router.put("/marketplace/buyer-profile", response_model=BuyerProfileIO)
def put_buyer_profile(body: BuyerProfileIO, db: DB, user: User = Depends(BuyerUser)):
    if body.buyer_type not in INDIVIDUAL_TYPES and not body.business_name:
        raise DomainError("Business name is required for business buyers")
    p = db.get(BuyerProfile, user.id) or BuyerProfile(user_id=user.id)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    db.add(p)
    db.commit()
    return p


# ------------------------------------------------------------------ products & listings


class ProductIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    category: Literal[PRODUCT_CATEGORIES]  # type: ignore[valid-type]
    unit: Literal[UNITS]  # type: ignore[valid-type]
    description: str | None = None
    farm_id: int | None = None


class ProductOut(ORM):
    id: int
    seller_id: int
    farm_id: int | None
    name: str
    category: str
    unit: str
    description: str | None
    is_active: bool


@router.get("/marketplace/products", response_model=list[ProductOut])
def my_products(db: DB, user: User = Depends(SellerUser)):
    return db.scalars(select(Product).where(Product.seller_id == user.id).order_by(Product.name)).all()


@router.post("/marketplace/products", response_model=ProductOut, status_code=201)
def create_product(body: ProductIn, db: DB, user: User = Depends(SellerUser)):
    if not db.get(SellerProfile, user.id):
        raise DomainError("Complete your seller profile first")
    if body.farm_id:
        from app.api.deps import resolve_farm_access
        resolve_farm_access(db, user, body.farm_id).require("owner")
    p = Product(seller_id=user.id, **body.model_dump())
    db.add(p)
    db.flush()
    audit.record(db, user_id=user.id, action="product.create", entity_type="product", entity_id=p.id)
    db.commit()
    return p


class ListingIn(BaseModel):
    product_id: int
    title: str = Field(min_length=3, max_length=150)
    description: str | None = None
    price_per_unit: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    quantity_available: Decimal = Field(ge=0)
    min_order_qty: Decimal = Field(default=Decimal("1"), gt=0)
    audience: Literal["household", "business", "both"] = "both"
    allows_delivery: bool = False
    allows_pickup: bool = True
    delivery_fee: Decimal = Field(default=Decimal("0"), ge=0)
    district: str | None = None
    state: str | None = None
    pincode: str | None = Field(default=None, pattern=r"^[0-9]{4,10}$")
    status: Literal["draft", "active"] = "active"
    subcategory: str | None = Field(default=None, max_length=40)
    attributes: dict | None = None

    @model_validator(mode="after")
    def _f(self):
        if not (self.allows_delivery or self.allows_pickup):
            raise ValueError("Allow delivery, pickup or both")
        return self


class ListingUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=150)
    description: str | None = None
    price_per_unit: Decimal | None = Field(default=None, gt=0)
    quantity_available: Decimal | None = Field(default=None, ge=0)
    min_order_qty: Decimal | None = Field(default=None, gt=0)
    allows_delivery: bool | None = None
    allows_pickup: bool | None = None
    delivery_fee: Decimal | None = Field(default=None, ge=0)
    status: Literal["draft", "active", "paused"] | None = None
    subcategory: str | None = Field(default=None, max_length=40)
    attributes: dict | None = None
    version: int


class ListingOut(ORM):
    id: int
    product_id: int
    seller_id: int
    title: str
    description: str | None
    category: str
    unit: str
    price_per_unit: Dec
    currency: str
    quantity_available: Dec
    min_order_qty: Dec
    audience: str
    allows_delivery: bool
    allows_pickup: bool
    delivery_fee: Dec
    district: str | None
    state: str | None
    pincode: str | None
    status: str
    moderation_note: str | None
    subcategory: str | None = None
    attributes: dict | None = None
    version: int
    created_at: datetime
    updated_at: datetime | None = None
    restricted: bool = False
    seller_name: str | None = None
    seller_badges: list[str] = []
    seller_rating: dict | None = None


def _listing_out(db, l: Listing, detail=False, cats: dict | None = None) -> ListingOut:
    o = ListingOut.model_validate(l)
    o.restricted = bs.is_restricted(cats if cats is not None else bs.category_map(db), l.category, l.subcategory)
    sp = db.get(SellerProfile, l.seller_id)
    o.seller_name = sp.business_name if sp else None
    o.seller_badges = trust_badges(db, l.seller_id)
    if detail:
        o.seller_rating = seller_rating(db, l.seller_id)
    return o


@router.get("/marketplace/listings", response_model=list[ListingOut])
def search_listings(db: DB, q: str | None = None, category: str | None = None, state: str | None = None,
                    district: str | None = None, audience: Literal["household", "business"] | None = None,
                    min_price: Decimal | None = None, max_price: Decimal | None = None,
                    delivery: bool | None = None, sort: Literal["newest", "price_asc", "price_desc"] = "newest",
                    limit: int = Query(30, le=100), offset: int = 0):
    """Public search. Only active, in-stock listings are shown."""
    stmt = select(Listing).where(Listing.status == "active", Listing.quantity_available > 0)
    if q:
        like = f"%{q.strip()[:80]}%"
        stmt = stmt.where(or_(Listing.title.ilike(like), Listing.description.ilike(like)))
    if category:
        stmt = stmt.where(Listing.category == category)
    if state:
        stmt = stmt.where(Listing.state.ilike(state))
    if district:
        stmt = stmt.where(Listing.district.ilike(district))
    if audience:
        stmt = stmt.where(Listing.audience.in_((audience, "both")))
    if min_price is not None:
        stmt = stmt.where(Listing.price_per_unit >= min_price)
    if max_price is not None:
        stmt = stmt.where(Listing.price_per_unit <= max_price)
    if delivery:
        stmt = stmt.where(Listing.allows_delivery)
    order = {"newest": Listing.created_at.desc(), "price_asc": Listing.price_per_unit.asc(),
             "price_desc": Listing.price_per_unit.desc()}[sort]
    cats = bs.category_map(db)
    return [_listing_out(db, l, cats=cats) for l in db.scalars(stmt.order_by(order).limit(limit).offset(offset))]


@router.get("/marketplace/listings/mine", response_model=list[ListingOut])
def my_listings(db: DB, user: User = Depends(SellerUser)):
    return [_listing_out(db, l) for l in db.scalars(select(Listing).where(Listing.seller_id == user.id)
                                                    .order_by(Listing.created_at.desc()))]


@router.get("/marketplace/listings/{listing_id}", response_model=ListingOut)
def get_listing(listing_id: int, db: DB):
    l = db.get(Listing, listing_id)
    if not l or l.status in ("removed", "draft"):
        raise NotFound("Listing not found")
    return _listing_out(db, l, detail=True)


@router.post("/marketplace/listings", response_model=ListingOut, status_code=201)
def create_listing(body: ListingIn, db: DB, user: User = Depends(SellerUser)):
    p = db.get(Product, body.product_id)
    if not p or p.seller_id != user.id:
        raise NotFound("Product not found")
    if body.min_order_qty > body.quantity_available and body.status == "active":
        raise DomainError("Minimum order is more than the available quantity")
    data = body.model_dump()
    data["subcategory"], data["attributes"] = bs.clean_taxonomy(db, p.category, body.subcategory, body.attributes)
    l = Listing(seller_id=user.id, category=p.category, unit=p.unit, **data)
    db.add(l)
    db.flush()
    bs.notify_saved_search_matches(db, l)
    audit.record(db, user_id=user.id, action="listing.create", entity_type="listing", entity_id=l.id,
                 after=audit.snapshot(l))
    db.commit()
    return _listing_out(db, l)


@router.patch("/marketplace/listings/{listing_id}", response_model=ListingOut)
def update_listing(listing_id: int, body: ListingUpdate, db: DB, user: User = Depends(SellerUser)):
    l = db.get(Listing, listing_id)
    if not l or l.seller_id != user.id:
        raise NotFound("Listing not found")
    if l.status == "removed":
        raise Forbidden("This listing was removed by moderation")
    if l.version != body.version:
        raise Conflict("This listing was changed elsewhere. Reload and try again.")
    before = audit.snapshot(l)
    was_available = l.status == "active" and l.quantity_available > 0
    changes = body.model_dump(exclude_unset=True, exclude={"version"})
    if "subcategory" in changes or "attributes" in changes:
        changes["subcategory"], changes["attributes"] = bs.clean_taxonomy(
            db, l.category, changes.get("subcategory", l.subcategory), changes.get("attributes", l.attributes))
    for k, v in changes.items():
        setattr(l, k, v)
    if not (l.allows_delivery or l.allows_pickup):
        raise DomainError("Allow delivery, pickup or both")
    if l.status == "sold_out" and l.quantity_available > 0:
        l.status = "active"
    db.flush()
    if not was_available:
        bs.notify_saved_search_matches(db, l)
    audit.record(db, user_id=user.id, action="listing.update", entity_type="listing", entity_id=l.id, before=before,
                 after=audit.snapshot(l))
    db.commit()
    return _listing_out(db, l)


@router.get("/marketplace/sellers/{seller_id}")
def seller_public(seller_id: int, db: DB):
    sp = db.get(SellerProfile, seller_id)
    if not sp:
        raise NotFound("Seller not found")
    reviews = db.scalars(select(Review).where(Review.seller_id == seller_id, Review.status == "visible")
                         .order_by(Review.id.desc()).limit(20)).all()
    return {"seller_id": seller_id, "business_name": sp.business_name, "seller_type": sp.seller_type,
            "description": sp.description, "district": sp.district, "state": sp.state,
            "badges": trust_badges(db, seller_id), "rating": seller_rating(db, seller_id),
            "reviews": [{"id": r.id, "overall": r.overall, "product_quality": r.product_quality,
                         "communication": r.communication, "accuracy": r.accuracy, "delivery": r.delivery,
                         "comment": r.comment, "seller_response": r.seller_response,
                         "created_at": r.created_at.isoformat()} for r in reviews]}


# ------------------------------------------------------------------ orders


class OrderItemIn(BaseModel):
    listing_id: int
    quantity: Decimal = Field(gt=0)


class OrderIn(BaseModel):
    items: list[OrderItemIn] = Field(min_length=1, max_length=50)
    fulfillment: Literal["delivery", "pickup"]
    delivery_address: str | None = Field(default=None, max_length=1000)
    delivery_address_id: int | None = None
    buyer_note: str | None = Field(default=None, max_length=1000)


class OrderOut(BaseModel):
    id: int
    order_number: str
    buyer_id: int
    seller_id: int
    status: str
    payment_status: str
    delivery_status: str
    fulfillment: str
    delivery_address: str | None
    buyer_note: str | None
    subtotal: str
    delivery_fee: str
    total: str
    currency: str
    created_at: datetime
    completed_at: datetime | None
    items: list[dict]
    history: list[dict]
    my_role: str | None
    allowed_actions: list[str]
    counterparty_name: str | None
    payment: dict | None
    reviewed: bool
    version: int


def _order_out(db, o: Order, user: User) -> OrderOut:
    role = actor_role(o, user)
    other = db.get(User, o.seller_id if role == "buyer" else o.buyer_id)
    sp = db.get(SellerProfile, o.seller_id)
    pay = latest_payment(db, o)
    return OrderOut(
        id=o.id, order_number=o.order_number, buyer_id=o.buyer_id, seller_id=o.seller_id, status=o.status,
        payment_status=o.payment_status, delivery_status=DELIVERY_STATUS[o.status], fulfillment=o.fulfillment,
        delivery_address=o.delivery_address, buyer_note=o.buyer_note, subtotal=str(o.subtotal),
        delivery_fee=str(o.delivery_fee), total=str(o.total), currency=o.currency, created_at=o.created_at,
        completed_at=o.completed_at,
        items=[{"id": i.id, "listing_id": i.listing_id, "product_name": i.product_name, "unit": i.unit,
                "quantity": str(i.quantity), "unit_price": str(i.unit_price), "line_total": str(i.line_total)}
               for i in o.items],
        history=[{"from": h.from_status, "to": h.to_status, "reason": h.reason, "at": h.created_at.isoformat()}
                 for h in o.history],
        my_role=role, allowed_actions=allowed_next(o, role),
        counterparty_name=(sp.business_name if role == "buyer" and sp else other.full_name if other else None),
        payment=None if not pay else {"id": pay.id, "provider": pay.provider, "status": pay.status,
                                      "provider_reference": pay.provider_reference, "method": pay.method,
                                      "checkout_url": pay.checkout_url, "amount": str(pay.amount)},
        reviewed=bool(db.scalar(select(Review.id).where(Review.order_id == o.id))), version=o.version)


def _get_order(db, user: User, order_id: int) -> Order:
    o = db.get(Order, order_id)
    if not o or actor_role(o, user) is None:
        raise NotFound("Order not found")
    return o


@router.post("/orders", response_model=OrderOut, status_code=201)
def create_order(body: OrderIn, db: DB, user: User = Depends(BuyerUser),
                 idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=100)):
    """Idempotent: retrying with the same Idempotency-Key returns the original order."""
    address = body.delivery_address
    if body.fulfillment == "delivery" and body.delivery_address_id:
        a = db.get(DeliveryAddress, body.delivery_address_id)
        if not a or a.user_id != user.id:
            raise NotFound("Address not found")
        address = a.formatted()
    o, created = place_order(db, user, items=[(i.listing_id, i.quantity) for i in body.items],
                             fulfillment=body.fulfillment, delivery_address=address, buyer_note=body.buyer_note,
                             idempotency_key=idempotency_key)
    if created:  # ordered lines leave the server cart; "saved for later" lines stay
        for item in db.scalars(select(CartItem).where(CartItem.user_id == user.id, CartItem.saved_for_later.is_(False),
                                                      CartItem.listing_id.in_([i.listing_id for i in body.items]))):
            db.delete(item)
    db.commit()
    return _order_out(db, o, user)


@router.get("/orders", response_model=list[OrderOut])
def list_orders(user: CurrentUser, db: DB, role: Literal["buyer", "seller"] = "buyer", status: str | None = None,
                limit: int = Query(50, le=200), offset: int = 0):
    col = Order.buyer_id if role == "buyer" else Order.seller_id
    stmt = select(Order).where(col == user.id)
    if status:
        stmt = stmt.where(Order.status.in_(status.split(",")))
    return [_order_out(db, o, user) for o in db.scalars(stmt.order_by(Order.id.desc()).limit(limit).offset(offset))]


@router.get("/orders/{order_id}", response_model=OrderOut)
def get_order(order_id: int, user: CurrentUser, db: DB):
    return _order_out(db, _get_order(db, user, order_id), user)


class OrderStatusIn(BaseModel):
    status: Literal["ACCEPTED", "PREPARING", "READY", "OUT_FOR_DELIVERY", "DELIVERED", "COMPLETED", "REJECTED",
                    "CANCELLED", "FAILED", "DISPUTED", "REFUNDED"]
    reason: str | None = Field(default=None, max_length=1000)
    version: int | None = None


@router.post("/orders/{order_id}/status", response_model=OrderOut)
def order_status(order_id: int, body: OrderStatusIn, user: CurrentUser, db: DB):
    o = db.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if not o or actor_role(o, user) is None:
        raise NotFound("Order not found")
    if body.version is not None and body.version != o.version:
        raise Conflict("Order changed; reload and try again")
    if body.status == "DISPUTED":
        raise DomainError("Open a dispute using the dispute form")
    transition(db, o, user, body.status, body.reason)
    if body.status == "REFUNDED":
        _refund(db, o)
    db.commit()
    return _order_out(db, o, user)


def _refund(db, o: Order) -> None:
    pay = db.scalar(select(PaymentReference).where(PaymentReference.order_id == o.id,
                                                   PaymentReference.status == "succeeded"))
    if not pay:
        raise DomainError("No successful payment to refund")
    get_payment_provider(pay.provider).refund(pay.provider_reference, pay.amount)
    apply_payment_status(db, pay, "refunded")


# ------------------------------------------------------------------ payments (references only)


class PaymentIn(BaseModel):
    provider: Literal[AVAILABLE_PROVIDERS] | None = None  # type: ignore[valid-type]
    method: str | None = Field(default=None, max_length=30)


@router.post("/orders/{order_id}/payments", status_code=201)
def start_payment(order_id: int, body: PaymentIn, user: CurrentUser, db: DB,
                  idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=100)):
    o = db.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if not o or o.buyer_id != user.id:
        raise NotFound("Order not found")
    key = f"order:{o.id}:{idempotency_key}"
    existing = db.scalar(select(PaymentReference).where(PaymentReference.idempotency_key == key))
    if existing:
        return _pay_out(existing)
    if o.payment_status == "paid":
        raise Conflict("Order is already paid")
    if o.status in ("REJECTED", "CANCELLED", "FAILED", "REFUNDED"):
        raise DomainError("This order can no longer be paid")
    provider = get_payment_provider(body.provider)
    res = provider.create_payment(amount=o.total, currency=o.currency, order_number=o.order_number,
                                  idempotency_key=key, method=body.method)
    pay = PaymentReference(order_id=o.id, payer_id=o.buyer_id, payee_id=o.seller_id, provider=provider.name,
                           provider_reference=res.provider_reference, idempotency_key=key, amount=o.total,
                           currency=o.currency, status=res.status, method=body.method,
                           checkout_url=res.checkout_url, provider_metadata=res.metadata)
    db.add(pay)
    db.flush()
    o.payment_status = "pending"
    audit.record(db, user_id=user.id, action="payment.create", entity_type="payment_reference", entity_id=pay.id,
                 after={"provider": provider.name, "amount": str(o.total)})
    db.commit()
    return _pay_out(pay)


def _pay_out(p: PaymentReference) -> dict:
    return {"id": p.id, "order_id": p.order_id, "provider": p.provider, "provider_reference": p.provider_reference,
            "status": p.status, "amount": str(p.amount), "currency": p.currency, "method": p.method,
            "checkout_url": p.checkout_url, "metadata": p.provider_metadata}


class ReceivedIn(BaseModel):
    external_reference: str = Field(min_length=3, max_length=120, description="e.g. UPI transaction id / receipt no.")


@router.post("/orders/{order_id}/payments/{payment_id}/confirm-received")
def confirm_received(order_id: int, payment_id: int, body: ReceivedIn, user: CurrentUser, db: DB):
    """Manual provider: the seller confirms they received the money outside Ovelo."""
    forbid_while_switched(user, "Recording a payment as received")
    pay = db.get(PaymentReference, payment_id)
    if not pay or pay.order_id != order_id or pay.payee_id != user.id:
        raise NotFound("Payment not found")
    if pay.provider != "manual":
        raise DomainError("Only manual payments are confirmed by the seller")
    pay.provider_metadata = {**(pay.provider_metadata or {}), "external_reference": body.external_reference,
                             "confirmed_by": user.id}
    apply_payment_status(db, pay, "succeeded")
    audit.record(db, user_id=user.id, action="payment.confirm_received", entity_type="payment_reference",
                 entity_id=pay.id, after={"external_reference": body.external_reference})
    db.commit()
    return _pay_out(pay)


@router.post("/payments/webhooks/{provider}")
async def payment_webhook(provider: str, request: Request, db: DB,
                          signature: str | None = Header(default=None, alias="X-Signature")):
    """Provider → Ovelo status updates. Signature-verified and deduplicated by event id."""
    body = await request.body()
    event = get_payment_provider(provider).verify_webhook(body, signature)
    event_id, ref, status = event.get("id"), event.get("provider_reference"), event.get("status")
    if not event_id or not ref or status not in ("pending", "succeeded", "failed", "refunded", "cancelled"):
        raise DomainError("Malformed event")
    if db.scalar(select(PaymentEvent.id).where(PaymentEvent.provider == provider, PaymentEvent.event_id == event_id)):
        return {"received": True, "duplicate": True}
    pay = db.scalar(select(PaymentReference).where(PaymentReference.provider == provider,
                                                   PaymentReference.provider_reference == ref).with_for_update())
    db.add(PaymentEvent(provider=provider, event_id=event_id, payment_reference_id=pay.id if pay else None,
                        event_type=f"payment.{status}", payload=event))
    if pay:
        if event.get("amount") and Decimal(str(event["amount"])) != pay.amount:
            raise DomainError("Amount mismatch")
        apply_payment_status(db, pay, status)
    db.commit()
    return {"received": True, "duplicate": False}


class SandboxSimIn(BaseModel):
    provider_reference: str
    outcome: Literal["succeeded", "failed"]


@router.post("/payments/sandbox/simulate")
async def sandbox_simulate(body: SandboxSimIn, user: CurrentUser, db: DB):
    """Development only: acts as the sandbox provider's checkout page completing, sending a signed webhook."""
    forbid_while_switched(user, "Recording a payment")
    if settings.is_production:
        raise NotFound("Not found")
    pay = db.scalar(select(PaymentReference).where(PaymentReference.provider == "sandbox",
                                                   PaymentReference.provider_reference == body.provider_reference))
    if not pay or pay.payer_id != user.id:
        raise NotFound("Payment not found")
    import json
    import secrets as _s
    raw = json.dumps({"id": "evt_" + _s.token_hex(8), "provider_reference": pay.provider_reference,
                      "status": body.outcome, "amount": str(pay.amount)}).encode()
    sig = SandboxProvider(settings.PAYMENT_WEBHOOK_SECRET).sign(raw)
    event = get_payment_provider("sandbox").verify_webhook(raw, sig)
    db.add(PaymentEvent(provider="sandbox", event_id=event["id"], payment_reference_id=pay.id,
                        event_type=f"payment.{body.outcome}", payload=event))
    apply_payment_status(db, pay, body.outcome)
    db.commit()
    return _pay_out(pay)


# ------------------------------------------------------------------ reviews & disputes


class ReviewIn(BaseModel):
    product_quality: int = Field(ge=1, le=5)
    communication: int = Field(ge=1, le=5)
    accuracy: int = Field(ge=1, le=5)
    delivery: int = Field(ge=1, le=5)
    overall: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=2000)


@router.post("/orders/{order_id}/review", status_code=201)
def review(order_id: int, body: ReviewIn, user: CurrentUser, db: DB):
    o = _get_order(db, user, order_id)
    if o.buyer_id != user.id:
        raise Forbidden("Only the buyer can review this order")
    if o.status != "COMPLETED":
        raise DomainError("Only completed orders can be reviewed")
    if db.scalar(select(Review.id).where(Review.order_id == o.id)):
        raise Conflict("You already reviewed this order")
    r = Review(order_id=o.id, reviewer_id=user.id, seller_id=o.seller_id, **body.model_dump())
    db.add(r)
    db.flush()
    audit.record(db, user_id=user.id, action="review.create", entity_type="review", entity_id=r.id)
    db.commit()
    return {"id": r.id}


class ResponseIn(BaseModel):
    response: str = Field(min_length=2, max_length=2000)


@router.post("/reviews/{review_id}/response")
def respond(review_id: int, body: ResponseIn, user: CurrentUser, db: DB):
    r = db.get(Review, review_id)
    if not r or r.seller_id != user.id:
        raise NotFound("Review not found")
    r.seller_response, r.seller_responded_at = body.response, utcnow()
    db.commit()
    return {"id": r.id}


@router.get("/reviews/received")
def reviews_received(user: CurrentUser, db: DB):
    rows = db.scalars(select(Review).where(Review.seller_id == user.id).order_by(Review.id.desc()).limit(100)).all()
    return [{"id": r.id, "order_id": r.order_id, "overall": r.overall, "comment": r.comment, "status": r.status,
             "seller_response": r.seller_response, "created_at": r.created_at.isoformat()} for r in rows]


class DisputeIn(BaseModel):
    reason: Literal["not_received", "quality", "quantity", "wrong_item", "payment", "other"]
    description: str = Field(min_length=10, max_length=4000)


@router.post("/orders/{order_id}/disputes", status_code=201)
def open_dispute(order_id: int, body: DisputeIn, user: CurrentUser, db: DB):
    o = db.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if not o or o.buyer_id != user.id:
        raise NotFound("Order not found")
    if db.scalar(select(Dispute.id).where(Dispute.order_id == o.id, Dispute.status.in_(("open", "under_review")))):
        raise Conflict("A dispute is already open for this order")
    d = Dispute(order_id=o.id, opened_by_id=user.id, order_status_before=o.status, reason=body.reason,
                description=body.description)
    transition(db, o, user, "DISPUTED", f"Dispute: {body.reason}")
    db.add(d)
    db.commit()
    return {"id": d.id, "status": d.status}


@router.get("/orders/{order_id}/disputes")
def order_disputes(order_id: int, user: CurrentUser, db: DB):
    _get_order(db, user, order_id)
    return [{"id": d.id, "reason": d.reason, "description": d.description, "status": d.status,
             "resolution": d.resolution, "created_at": d.created_at.isoformat()}
            for d in db.scalars(select(Dispute).where(Dispute.order_id == order_id).order_by(Dispute.id))]


# ------------------------------------------------------------------ ledger


@router.get("/transactions")
def my_transactions(user: CurrentUser, db: DB, role: Literal["buyer", "seller"] = "seller",
                    limit: int = Query(100, le=500), offset: int = 0):
    col = Transaction.buyer_id if role == "buyer" else Transaction.seller_id
    rows = db.scalars(select(Transaction).where(col == user.id).order_by(Transaction.completed_at.desc())
                      .limit(limit).offset(offset)).all()
    total = db.scalar(select(func.coalesce(func.sum(Transaction.line_total), 0)).where(col == user.id))
    return {"total_value": str(total), "items": [{
        "transaction_ref": t.transaction_ref, "order_id": t.order_id, "product_name": t.product_name,
        "quantity": str(t.quantity), "unit": t.unit, "unit_price": str(t.unit_price), "line_total": str(t.line_total),
        "order_total": str(t.order_total), "payment_status": t.payment_status, "order_status": t.order_status,
        "delivery_status": t.delivery_status, "completed_at": t.completed_at.isoformat(),
        "buyer_id": t.buyer_id, "seller_id": t.seller_id} for t in rows]}


@router.get("/marketplace/seller/summary")
def seller_summary(db: DB, user: User = Depends(SellerUser)):
    by_status = dict(db.execute(select(Order.status, func.count(Order.id)).where(Order.seller_id == user.id)
                                .group_by(Order.status)).all())
    sales = db.scalar(select(func.coalesce(func.sum(Transaction.line_total), 0)).where(
        Transaction.seller_id == user.id))
    active = db.scalar(select(func.count(Listing.id)).where(Listing.seller_id == user.id, Listing.status == "active"))
    return {"orders_by_status": by_status, "completed_sales": str(sales), "active_listings": active,
            "rating": seller_rating(db, user.id), "badges": trust_badges(db, user.id),
            "has_profile": db.get(SellerProfile, user.id) is not None}


# ------------------------------------------------------------------ verification requests


class VerificationIn(BaseModel):
    verification_type: Literal["identity", "farm", "business", "supplier", "veterinarian"]
    farm_id: int | None = None
    note: str | None = Field(default=None, max_length=2000)
    document_ids: list[int] = []


@router.post("/verifications", status_code=201)
def request_verification(body: VerificationIn, user: CurrentUser, db: DB):
    if body.verification_type == "veterinarian":
        raise DomainError("Veterinarian credentials are reviewed from your veterinarian profile (Profile & verification)")
    if body.verification_type == "farm":
        if not body.farm_id:
            raise DomainError("Choose the farm to verify")
        from app.api.deps import resolve_farm_access
        resolve_farm_access(db, user, body.farm_id).require("owner")
    if db.scalar(select(Verification.id).where(Verification.user_id == user.id,
                                               Verification.verification_type == body.verification_type,
                                               Verification.status == "pending",
                                               Verification.farm_id.is_(body.farm_id) if body.farm_id is None
                                               else Verification.farm_id == body.farm_id)):
        raise Conflict("A request is already pending")
    v = Verification(user_id=user.id, farm_id=body.farm_id, verification_type=body.verification_type,
                     method="document_review", submitted_note=body.note, document_ids=body.document_ids or None)
    db.add(v)
    db.flush()
    audit.record(db, user_id=user.id, action="verification.request", entity_type="verification", entity_id=v.id)
    db.commit()
    return {"id": v.id, "status": v.status}


@router.get("/verifications/me")
def my_verifications(user: CurrentUser, db: DB):
    rows = db.scalars(select(Verification).where(Verification.user_id == user.id).order_by(Verification.id.desc()))
    return [{"id": v.id, "verification_type": v.verification_type, "status": v.status, "farm_id": v.farm_id,
             "method": v.method, "review_note": v.review_note, "created_at": v.created_at.isoformat(),
             "reviewed_at": v.reviewed_at.isoformat() if v.reviewed_at else None} for v in rows]
