"""Suppliers, inventory, expenses, revenues."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedByMixin, Money, TimestampMixin, VersionedMixin
from app.models._common import check_in, check_nonneg_nullable

INVENTORY_CATEGORIES = ("feed", "medicine", "vaccine", "litter", "equipment", "disinfectant", "chicks", "other")
INVENTORY_TXN_TYPES = ("purchase", "consumption", "adjustment", "return", "wastage")
EXPENSE_CATEGORIES = (
    "chicks", "feed", "medicine", "vaccine", "labor", "electricity", "water", "maintenance", "litter",
    "transport", "rent", "equipment", "other",
)
REVENUE_CATEGORIES = ("bird_sale", "egg_sale", "manure_sale", "company_settlement", "other")


class Supplier(TimestampMixin, Base):
    __tablename__ = "suppliers"
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    supplies: Mapped[str | None] = mapped_column(String(150))  # e.g. "chicks, feed"
    contact_name: Mapped[str | None] = mapped_column(String(150))
    phone: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(255))
    address: Mapped[str | None] = mapped_column(Text)


class InventoryItem(VersionedMixin, TimestampMixin, Base):
    __tablename__ = "inventory_items"
    __table_args__ = (
        check_in("category", INVENTORY_CATEGORIES),
        CheckConstraint("quantity_on_hand >= 0", name="no_negative_stock"),
        check_nonneg_nullable("reorder_level"),
        check_nonneg_nullable("average_unit_cost"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)  # kg, bag, litre, dose, piece
    quantity_on_hand: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False, default=0, server_default="0")
    reorder_level: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    average_unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    default_supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id", ondelete="SET NULL"))


Index("uq_inventory_farm_name", InventoryItem.farm_id, func.lower(InventoryItem.name), unique=True)


class InventoryTransaction(CreatedByMixin, Base):
    """Append-only stock movement. quantity_delta is signed; balance_after is the stock after applying."""

    __tablename__ = "inventory_transactions"
    __table_args__ = (
        check_in("txn_type", INVENTORY_TXN_TYPES),
        CheckConstraint("quantity_delta <> 0", name="delta_nonzero"),
        CheckConstraint("balance_after >= 0", name="balance_nonneg"),
        CheckConstraint("txn_type <> 'purchase' OR quantity_delta > 0", name="purchase_positive"),
        CheckConstraint("txn_type NOT IN ('consumption','wastage') OR quantity_delta < 0", name="consumption_negative"),
        Index("ix_inv_txn_item_time", "item_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("inventory_items.id", ondelete="CASCADE"), nullable=False)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id", ondelete="SET NULL"))
    shed_id: Mapped[int | None] = mapped_column(ForeignKey("sheds.id", ondelete="SET NULL"))
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id", ondelete="SET NULL"))
    txn_type: Mapped[str] = mapped_column(String(20), nullable=False)
    quantity_delta: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    balance_after: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(120))
    client_ref: Mapped[str | None] = mapped_column(String(64), unique=True)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Expense(CreatedByMixin, TimestampMixin, Base):
    __tablename__ = "expenses"
    __table_args__ = (
        check_in("category", EXPENSE_CATEGORIES),
        CheckConstraint("amount > 0", name="amount_positive"),
        Index("ix_expenses_farm_date", "farm_id", "expense_date"),
        Index("ix_expenses_batch", "batch_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id", ondelete="SET NULL"))
    shed_id: Mapped[int | None] = mapped_column(ForeignKey("sheds.id", ondelete="SET NULL"))
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id", ondelete="SET NULL"))
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    expense_date: Mapped[date] = mapped_column(Date, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    invoice_number: Mapped[str | None] = mapped_column(String(80))
    payment_method: Mapped[str | None] = mapped_column(String(30))
    payment_reference: Mapped[str | None] = mapped_column(String(120))
    client_ref: Mapped[str | None] = mapped_column(String(64), unique=True)


class Revenue(CreatedByMixin, TimestampMixin, Base):
    __tablename__ = "revenues"
    __table_args__ = (
        check_in("category", REVENUE_CATEGORIES),
        CheckConstraint("amount > 0", name="amount_positive"),
        check_nonneg_nullable("birds_sold"),
        check_nonneg_nullable("weight_kg"),
        check_nonneg_nullable("unit_price"),
        Index("ix_revenues_farm_date", "farm_id", "revenue_date"),
        Index("ix_revenues_batch", "batch_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id", ondelete="SET NULL"))
    category: Mapped[str] = mapped_column(String(25), nullable=False)
    birds_sold: Mapped[int | None] = mapped_column()
    weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    price_basis: Mapped[str | None] = mapped_column(String(10))  # per_kg | per_bird | per_unit
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    revenue_date: Mapped[date] = mapped_column(Date, nullable=False)
    buyer_name: Mapped[str | None] = mapped_column(String(150))
    settlement_id: Mapped[int | None] = mapped_column(ForeignKey("settlements.id", ondelete="SET NULL"), unique=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="SET NULL"))
    payment_reference: Mapped[str | None] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    client_ref: Mapped[str | None] = mapped_column(String(64), unique=True)
