"""Buyer workspace (stage 1): business verification history, delivery addresses, saved items, saved searches and
alerts, server-side cart, and the admin-managed marketplace category tree.

The buyer profile itself extends the existing `buyer_profiles` table (see app.models.marketplace.BuyerProfile).
Nothing here holds money: carts are wish lists until checkout, and checkout re-prices everything on the server."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Money, TimestampMixin

BUYER_TYPES = (
    "individual", "retailer", "wholesaler", "distributor", "horeca", "supermarket", "processor", "institution",
    "farm_owner", "trader",
    "household", "business",  # legacy values from the first marketplace release; still accepted
)
# Individual shoppers get the simple experience; every other type is a commercial buyer.
INDIVIDUAL_TYPES = ("individual", "household")
BUYER_STATUSES = ("not_submitted", "pending", "needs_info", "verified", "rejected", "suspended")


class BuyerVerificationEvent(Base):
    """Every change to a buyer's business verification status. `evidence` is admin-only."""

    __tablename__ = "buyer_verification_events"
    __table_args__ = (Index("ix_buyer_events_user", "buyer_user_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    buyer_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    from_status: Mapped[str] = mapped_column(String(15), nullable=False)
    to_status: Mapped[str] = mapped_column(String(15), nullable=False)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    note: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[str | None] = mapped_column(Text)
    snapshot: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DeliveryAddress(TimestampMixin, Base):
    __tablename__ = "delivery_addresses"
    __table_args__ = (
        Index("ix_delivery_addresses_user", "user_id"),
        Index("uq_delivery_address_default", "user_id", unique=True, postgresql_where=text("is_default")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    label: Mapped[str] = mapped_column(String(60), nullable=False)
    contact_name: Mapped[str | None] = mapped_column(String(120))
    contact_phone: Mapped[str | None] = mapped_column(String(20))
    line1: Mapped[str] = mapped_column(String(250), nullable=False)
    line2: Mapped[str | None] = mapped_column(String(250))
    city: Mapped[str | None] = mapped_column(String(120))
    district: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str | None] = mapped_column(String(120))
    pincode: Mapped[str | None] = mapped_column(String(12))
    instructions: Mapped[str | None] = mapped_column(String(300))
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")

    def formatted(self) -> str:
        parts = [self.contact_name, self.line1, self.line2, self.city, self.district, self.state, self.pincode]
        text = ", ".join(p for p in parts if p)
        if self.contact_phone:
            text += f" (Phone {self.contact_phone})"
        if self.instructions:
            text += f". {self.instructions}"
        return text


class SavedListing(Base):
    __tablename__ = "saved_listings"
    __table_args__ = (UniqueConstraint("user_id", "listing_id", name="uq_saved_listing"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SavedSeller(Base):
    __tablename__ = "saved_sellers"
    __table_args__ = (
        UniqueConstraint("user_id", "seller_id", name="uq_saved_seller"),
        CheckConstraint("user_id <> seller_id", name="not_self"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ListingView(Base):
    """One row per buyer and listing; viewed_at moves forward on each visit (recently viewed list)."""

    __tablename__ = "listing_views"
    __table_args__ = (
        UniqueConstraint("user_id", "listing_id", name="uq_listing_view"),
        Index("ix_listing_views_user_time", "user_id", "viewed_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"), nullable=False)
    viewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SavedSearch(Base):
    """A saved marketplace search. With `notify` on, new matching listings create one in-app notification each."""

    __tablename__ = "saved_searches"
    __table_args__ = (Index("ix_saved_searches_notify", "notify"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    query: Mapped[dict] = mapped_column(JSONB, nullable=False)
    notify: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    last_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CartItem(TimestampMixin, Base):
    """Server-side cart line. Not a reservation: stock and price are checked again at checkout."""

    __tablename__ = "cart_items"
    __table_args__ = (
        UniqueConstraint("user_id", "listing_id", name="uq_cart_item"),
        CheckConstraint("quantity > 0", name="qty_positive"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    saved_for_later: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    price_when_added: Mapped[Decimal] = mapped_column(Money, nullable=False)


class MarketCategory(TimestampMixin, Base):
    """Admin-managed category tree. Top-level codes match listings.category; children are listings.subcategory.

    `attributes` describes category-specific fields, e.g. [{"key": "breed", "label": "Breed", "type": "text"},
    {"key": "avg_weight_kg", "label": "Average weight", "type": "number", "unit": "kg"}]. Restricted categories
    (regulated veterinary medicines) can be listed for enquiry but never bought through checkout."""

    __tablename__ = "market_categories"
    __table_args__ = (Index("ix_market_categories_parent", "parent_code", "sort_order"),)
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    parent_code: Mapped[str | None] = mapped_column(ForeignKey("market_categories.code", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    restricted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    restriction_note: Mapped[str | None] = mapped_column(Text)
    attributes: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")


__all__ = [
    "BUYER_STATUSES", "BUYER_TYPES", "INDIVIDUAL_TYPES", "BuyerVerificationEvent", "CartItem", "DeliveryAddress",
    "ListingView", "MarketCategory", "SavedListing", "SavedSearch", "SavedSeller",
]
