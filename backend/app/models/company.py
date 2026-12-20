from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedByMixin, Money, TimestampMixin, VersionedMixin
from app.models._common import check_in, check_nonneg, check_nonneg_nullable

PAYMENT_MODELS = ("per_kg", "per_bird", "fixed")
CONTRACT_STATUSES = ("draft", "active", "expired", "terminated")
SETTLEMENT_STATUSES = ("draft", "confirmed", "paid", "disputed")


class Company(TimestampMixin, Base):
    """An integrator / contracting company. Created by farm owners (scoped) or admins (global)."""

    __tablename__ = "companies"
    __table_args__ = (
        Index("uq_companies_preset_name", text("lower(name)"), unique=True, postgresql_where=text("is_preset")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    registration_number: Mapped[str | None] = mapped_column(String(80))
    contact_name: Mapped[str | None] = mapped_column(String(150))
    contact_phone: Mapped[str | None] = mapped_column(String(20))
    contact_email: Mapped[str | None] = mapped_column(String(255))
    address: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Well-known integrators offered to every farm; created by the platform, not by a user.
    is_preset: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")


class CompanyRelationship(TimestampMixin, Base):
    __tablename__ = "company_relationships"
    __table_args__ = (
        UniqueConstraint("company_id", "farm_id", name="uq_company_farm"),
        check_in("status", ("active", "ended")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default="active")
    started_on: Mapped[date | None] = mapped_column(Date)
    ended_on: Mapped[date | None] = mapped_column(Date)


class Contract(VersionedMixin, CreatedByMixin, TimestampMixin, Base):
    __tablename__ = "contracts"
    __table_args__ = (
        check_in("payment_model", PAYMENT_MODELS),
        check_in("status", CONTRACT_STATUSES),
        check_nonneg("rate"),
        check_nonneg_nullable("target_fcr"),
        check_nonneg_nullable("fcr_incentive_per_kg_per_point"),
        check_nonneg_nullable("allowed_mortality_pct"),
        check_nonneg_nullable("mortality_deduction_per_bird"),
        CheckConstraint("end_date IS NULL OR start_date IS NULL OR end_date >= start_date", name="dates_ordered"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False, index=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    reference: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default="active")
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    payment_model: Mapped[str] = mapped_column(String(20), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Money, nullable=False)  # per kg / per bird / fixed amount
    target_fcr: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    fcr_incentive_per_kg_per_point: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    allowed_mortality_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    mortality_deduction_per_bird: Mapped[Decimal | None] = mapped_column(Money)
    terms_text: Mapped[str | None] = mapped_column(Text)
    extra_rules: Mapped[dict | None] = mapped_column(JSONB)  # free-form contract clauses (metadata only)


class Settlement(VersionedMixin, CreatedByMixin, TimestampMixin, Base):
    """Company settlement for one batch. Amounts are computed deterministically by the profit engine."""

    __tablename__ = "settlements"
    __table_args__ = (
        UniqueConstraint("batch_id", name="uq_settlement_batch"),
        check_in("status", SETTLEMENT_STATUSES),
        check_nonneg("growing_payment"),
        check_nonneg("incentives"),
        check_nonneg("deductions"),
        CheckConstraint("net_settlement = growing_payment + incentives - deductions", name="net_consistent"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id", ondelete="RESTRICT"), nullable=False)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False)
    contract_id: Mapped[int | None] = mapped_column(ForeignKey("contracts.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", server_default="draft")
    birds_delivered: Mapped[int] = mapped_column(nullable=False)
    weight_delivered_kg: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    feed_consumed_kg: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    growing_payment: Mapped[Decimal] = mapped_column(Money, nullable=False)
    incentives: Mapped[Decimal] = mapped_column(Money, nullable=False)
    deductions: Mapped[Decimal] = mapped_column(Money, nullable=False)
    net_settlement: Mapped[Decimal] = mapped_column(Money, nullable=False)
    calculation: Mapped[dict] = mapped_column(JSONB, nullable=False)  # breakdown snapshot (audit trail)
    payment_reference: Mapped[str | None] = mapped_column(String(120))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
