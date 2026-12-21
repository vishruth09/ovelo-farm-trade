"""Marketplace: profiles, products, listings, orders, payments (references only), ledger, reviews, disputes,
verification. Ovelo never holds customer money: payments live at an external regulated provider and only
references/statuses are stored here."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, SmallInteger, String, Text,
    UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy import text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Money, TimestampMixin, VersionedMixin
from app.models._common import check_in, check_nonneg
from app.models.buyer import BUYER_STATUSES, BUYER_TYPES

PRODUCT_CATEGORIES = ("live_birds", "eggs", "chicks", "meat", "feed", "medicine", "equipment", "manure", "other")
UNITS = ("kg", "bird", "tray", "dozen", "piece", "bag", "litre", "box")
LISTING_STATUSES = ("draft", "active", "paused", "sold_out", "removed")
AUDIENCES = ("household", "business", "both")
ORDER_STATUSES = (
    "PLACED", "ACCEPTED", "PREPARING", "READY", "OUT_FOR_DELIVERY", "DELIVERED", "COMPLETED",
    "REJECTED", "CANCELLED", "FAILED", "REFUNDED", "DISPUTED",
)
PAYMENT_STATUSES = ("unpaid", "pending", "paid", "failed", "refunded", "cancelled")
PAYMENT_REF_STATUSES = ("created", "pending", "succeeded", "failed", "refunded", "cancelled")
VERIFICATION_TYPES = ("phone", "email", "identity", "farm", "business", "supplier", "veterinarian")
VERIFICATION_STATUSES = ("pending", "approved", "rejected", "revoked")


class SellerProfile(TimestampMixin, Base):
    __tablename__ = "seller_profiles"
    __table_args__ = (check_in("seller_type", ("farmer", "supplier", "trader", "company")),)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    business_name: Mapped[str] = mapped_column(String(150), nullable=False)
    seller_type: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    farm_id: Mapped[int | None] = mapped_column(ForeignKey("farms.id", ondelete="SET NULL"))
    district: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str | None] = mapped_column(String(120))
    pincode: Mapped[str | None] = mapped_column(String(12))


class BuyerProfile(TimestampMixin, Base):
    __tablename__ = "buyer_profiles"
    __table_args__ = (
        check_in("buyer_type", BUYER_TYPES),
        check_in("verification_status", BUYER_STATUSES),
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    buyer_type: Mapped[str] = mapped_column(String(20), nullable=False)
    business_name: Mapped[str | None] = mapped_column(String(150))
    tax_id: Mapped[str | None] = mapped_column(String(30))
    default_address: Mapped[str | None] = mapped_column(Text)
    district: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str | None] = mapped_column(String(120))
    pincode: Mapped[str | None] = mapped_column(String(12))
    # Stage 1 buyer workspace
    city: Mapped[str | None] = mapped_column(String(120))
    contact_phone: Mapped[str | None] = mapped_column(String(20))
    billing_address: Mapped[str | None] = mapped_column(Text)
    business_registration_number: Mapped[str | None] = mapped_column(String(60))
    preferred_categories: Mapped[list[str]] = mapped_column(ARRAY(String(40)), nullable=False, server_default="{}")
    preferred_locations: Mapped[list[str]] = mapped_column(ARRAY(String(120)), nullable=False, server_default="{}")
    preferred_language: Mapped[str | None] = mapped_column(String(10))
    purchase_volume_note: Mapped[str | None] = mapped_column(String(300))
    document_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False, server_default="{}")
    verification_status: Mapped[str] = mapped_column(String(15), nullable=False, default="not_submitted",
                                                     server_default="not_submitted")
    status_note: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Product(TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (check_in("category", PRODUCT_CATEGORIES), check_in("unit", UNITS))
    id: Mapped[int] = mapped_column(primary_key=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    farm_id: Mapped[int | None] = mapped_column(ForeignKey("farms.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    unit: Mapped[str] = mapped_column(String(10), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")


class Listing(VersionedMixin, TimestampMixin, Base):
    __tablename__ = "listings"
    __table_args__ = (
        check_in("status", LISTING_STATUSES),
        check_in("audience", AUDIENCES),
        CheckConstraint("price_per_unit > 0", name="price_positive"),
        check_nonneg("quantity_available"),
        CheckConstraint("min_order_qty > 0", name="min_qty_positive"),
        check_nonneg("delivery_fee"),
        CheckConstraint("allows_delivery OR allows_pickup", name="has_fulfillment"),
        Index("ix_listings_search", "status", "category", "state", "district"),
        Index("ix_listings_subcategory", "subcategory"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), nullable=False, index=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(20), nullable=False)  # denormalized for search
    unit: Mapped[str] = mapped_column(String(10), nullable=False)
    price_per_unit: Mapped[Decimal] = mapped_column(Money, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")
    quantity_available: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    min_order_qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False, default=1, server_default="1")
    audience: Mapped[str] = mapped_column(String(10), nullable=False, default="both", server_default="both")
    allows_delivery: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    allows_pickup: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    delivery_fee: Mapped[Decimal] = mapped_column(Money, nullable=False, default=0, server_default="0")
    district: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str | None] = mapped_column(String(120))
    pincode: Mapped[str | None] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active", server_default="active")
    moderation_note: Mapped[str | None] = mapped_column(Text)
    subcategory: Mapped[str | None] = mapped_column(String(40))
    attributes: Mapped[dict | None] = mapped_column(JSONB)


class Order(VersionedMixin, TimestampMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (
        check_in("status", ORDER_STATUSES),
        check_in("payment_status", PAYMENT_STATUSES),
        check_in("fulfillment", ("delivery", "pickup")),
        UniqueConstraint("buyer_id", "idempotency_key", name="uq_order_buyer_idem"),
        CheckConstraint("subtotal >= 0 AND delivery_fee >= 0 AND total = subtotal + delivery_fee", name="totals"),
        CheckConstraint("buyer_id <> seller_id", name="no_self_order"),
        Index("ix_orders_seller_status", "seller_id", "status"),
        Index("ix_orders_buyer_created", "buyer_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    order_number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PLACED", server_default="PLACED")
    payment_status: Mapped[str] = mapped_column(String(12), nullable=False, default="unpaid", server_default="unpaid")
    fulfillment: Mapped[str] = mapped_column(String(10), nullable=False)
    delivery_address: Mapped[str | None] = mapped_column(Text)
    buyer_note: Mapped[str | None] = mapped_column(Text)
    subtotal: Mapped[Decimal] = mapped_column(Money, nullable=False)
    delivery_fee: Mapped[Decimal] = mapped_column(Money, nullable=False)
    total: Mapped[Decimal] = mapped_column(Money, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    items: Mapped[list["OrderItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    history: Mapped[list["OrderStatusHistory"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="OrderStatusHistory.id"
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="qty_positive"),
        CheckConstraint("unit_price > 0", name="price_positive"),
        CheckConstraint("line_total = round(quantity * unit_price, 2)", name="line_total_consistent"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id", ondelete="RESTRICT"), nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), nullable=False)
    product_name: Mapped[str] = mapped_column(String(150), nullable=False)  # snapshot at purchase time
    unit: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Money, nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Money, nullable=False)


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PaymentReference(TimestampMixin, Base):
    """Reference to a payment processed by an external provider. No card data, no balances."""

    __tablename__ = "payment_references"
    __table_args__ = (
        check_in("status", PAYMENT_REF_STATUSES),
        UniqueConstraint("provider", "provider_reference", name="uq_payment_provider_ref"),
        UniqueConstraint("idempotency_key", name="uq_payment_idem"),
        CheckConstraint("amount > 0", name="amount_positive"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="RESTRICT"), index=True)
    payer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    payee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    provider_reference: Mapped[str] = mapped_column(String(120), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    method: Mapped[str | None] = mapped_column(String(30))  # upi, card, netbanking, cash_on_delivery ...
    checkout_url: Mapped[str | None] = mapped_column(Text)
    provider_metadata: Mapped[dict | None] = mapped_column(JSONB)  # non-sensitive provider info only
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PaymentEvent(Base):
    """Inbound provider webhook events, deduplicated by (provider, event_id)."""

    __tablename__ = "payment_events"
    __table_args__ = (UniqueConstraint("provider", "event_id", name="uq_payment_event"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    event_id: Mapped[str] = mapped_column(String(120), nullable=False)
    payment_reference_id: Mapped[int | None] = mapped_column(ForeignKey("payment_references.id", ondelete="SET NULL"))
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Transaction(Base):
    """Durable ledger row per order line, written once when an order completes."""

    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("order_item_id", name="uq_transaction_order_item"),
        CheckConstraint("quantity > 0 AND unit_price > 0 AND line_total > 0", name="positive_amounts"),
        Index("ix_transactions_seller_time", "seller_id", "completed_at"),
        Index("ix_transactions_buyer_time", "buyer_id", "completed_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    transaction_ref: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False, index=True)
    order_item_id: Mapped[int] = mapped_column(ForeignKey("order_items.id", ondelete="RESTRICT"), nullable=False)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), nullable=False)
    product_name: Mapped[str] = mapped_column(String(150), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    unit: Mapped[str] = mapped_column(String(10), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Money, nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Money, nullable=False)
    order_total: Mapped[Decimal] = mapped_column(Money, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    payment_reference_id: Mapped[int | None] = mapped_column(ForeignKey("payment_references.id", ondelete="RESTRICT"))
    payment_status: Mapped[str] = mapped_column(String(12), nullable=False)
    order_status: Mapped[str] = mapped_column(String(20), nullable=False)
    delivery_status: Mapped[str] = mapped_column(String(20), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _rating(name: str) -> CheckConstraint:
    return CheckConstraint(f"{name} BETWEEN 1 AND 5", name=f"{name}_range")


class Review(TimestampMixin, Base):
    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_review_order"),
        check_in("status", ("visible", "hidden", "flagged")),
        _rating("product_quality"), _rating("communication"), _rating("accuracy"), _rating("delivery"),
        _rating("overall"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    product_quality: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    communication: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    accuracy: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    delivery: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    overall: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="visible", server_default="visible")
    moderation_note: Mapped[str | None] = mapped_column(Text)
    seller_response: Mapped[str | None] = mapped_column(Text)
    seller_responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Dispute(TimestampMixin, Base):
    __tablename__ = "disputes"
    __table_args__ = (
        check_in("status", ("open", "under_review", "resolved", "rejected")),
        Index("uq_dispute_open_per_order", "order_id", unique=True,
              postgresql_where=text("status IN ('open','under_review')")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False, index=True)
    opened_by_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    order_status_before: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(60), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(15), nullable=False, default="open", server_default="open")
    resolution: Mapped[str | None] = mapped_column(Text)
    resolved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Verification(TimestampMixin, Base):
    """Factual verification records. Status changes only via OTP proof or admin review."""

    __tablename__ = "verifications"
    __table_args__ = (
        check_in("verification_type", VERIFICATION_TYPES),
        check_in("status", VERIFICATION_STATUSES),
        CheckConstraint("verification_type <> 'farm' OR farm_id IS NOT NULL", name="farm_type_has_farm"),
        Index("ix_verifications_user_type", "user_id", "verification_type", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    farm_id: Mapped[int | None] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"))
    verification_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending", server_default="pending")
    method: Mapped[str] = mapped_column(String(30), nullable=False)  # otp, document_review, site_visit
    submitted_note: Mapped[str | None] = mapped_column(Text)
    document_ids: Mapped[list | None] = mapped_column(JSONB)
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
