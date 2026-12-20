from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.permissions import MEMBER_ROLES
from app.db.base import Base, CreatedByMixin, Money, TimestampMixin, VersionedMixin
from app.models._common import check_in, check_nonneg, check_nonneg_nullable

POULTRY_TYPES = ("broiler", "layer", "breeder", "country_chicken", "duck", "turkey", "quail", "mixed", "other")
FARM_TYPES = ("company_contract", "independent", "mixed")
FARM_STATUSES = ("active", "archived")
SHED_STATUSES = ("active", "inactive", "archived")
BATCH_TYPES = ("company", "independent")
# integration = company contract farming (company supplies inputs, farmer paid a growing charge); own; leased shed.
CONTRACT_TYPES = ("integration", "own", "leased")
BATCH_STATUSES = ("planned", "active", "completed", "closed", "cancelled")
EQUIPMENT_STATUSES = ("working", "problem", "under_repair", "retired")


class Farm(VersionedMixin, TimestampMixin, Base):
    __tablename__ = "farms"
    __table_args__ = (
        check_in("poultry_type", POULTRY_TYPES),
        check_in("farm_type", FARM_TYPES),
        check_in("status", FARM_STATUSES),
        check_nonneg_nullable("capacity_birds"),
        check_nonneg_nullable("area_sq_m"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    poultry_type: Mapped[str] = mapped_column(String(30), nullable=False)
    farm_type: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default="active")
    address: Mapped[str | None] = mapped_column(Text)
    village: Mapped[str | None] = mapped_column(String(120))
    district: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str | None] = mapped_column(String(120))
    pincode: Mapped[str | None] = mapped_column(String(12))
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    contact_name: Mapped[str | None] = mapped_column(String(150))
    contact_phone: Mapped[str | None] = mapped_column(String(20))
    capacity_birds: Mapped[int | None] = mapped_column(Integer)
    area_sq_m: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    operating_notes: Mapped[str | None] = mapped_column(Text)

    sheds: Mapped[list["Shed"]] = relationship(back_populates="farm", order_by="Shed.name")
    members: Mapped[list["FarmMember"]] = relationship(back_populates="farm", cascade="all, delete-orphan")
    settings: Mapped["FarmSettings | None"] = relationship(uselist=False, cascade="all, delete-orphan")


class FarmSettings(TimestampMixin, Base):
    """User-configurable alert thresholds. Null = not configured (no threshold alert fires)."""

    __tablename__ = "farm_settings"
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), primary_key=True)
    temp_min_c: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    temp_max_c: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    humidity_min_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    humidity_max_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    daily_mortality_pct_threshold: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    feed_deviation_pct_threshold: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    water_deviation_pct_threshold: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    missing_record_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=18, server_default="18")
    batch_ending_days: Mapped[int] = mapped_column(Integer, nullable=False, default=3, server_default="3")
    __table_args__ = (
        CheckConstraint("missing_record_hour BETWEEN 0 AND 23", name="missing_record_hour_range"),
        CheckConstraint("temp_min_c IS NULL OR temp_max_c IS NULL OR temp_min_c < temp_max_c", name="temp_range"),
        CheckConstraint(
            "humidity_min_pct IS NULL OR humidity_max_pct IS NULL OR humidity_min_pct < humidity_max_pct",
            name="humidity_range",
        ),
    )


class FarmMember(TimestampMixin, Base):
    __tablename__ = "farm_members"
    __table_args__ = (
        UniqueConstraint("farm_id", "user_id", name="uq_farm_member"),
        check_in("role", MEMBER_ROLES),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    can_view_finance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")

    farm: Mapped[Farm] = relationship(back_populates="members")
    shed_access: Mapped[list["FarmMemberShed"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class FarmMemberShed(Base):
    """Optional shed-level restriction: if a member has rows here, they only see those sheds."""

    __tablename__ = "farm_member_sheds"
    member_id: Mapped[int] = mapped_column(ForeignKey("farm_members.id", ondelete="CASCADE"), primary_key=True)
    shed_id: Mapped[int] = mapped_column(ForeignKey("sheds.id", ondelete="CASCADE"), primary_key=True)


class Shed(VersionedMixin, TimestampMixin, Base):
    __tablename__ = "sheds"
    __table_args__ = (
        UniqueConstraint("farm_id", "name", name="uq_shed_farm_name"),
        check_in("status", SHED_STATUSES),
        check_nonneg("capacity_birds"),
        check_nonneg_nullable("length_m"),
        check_nonneg_nullable("width_m"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    capacity_birds: Mapped[int] = mapped_column(Integer, nullable=False)
    length_m: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    width_m: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    housing_type: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default="active")
    notes: Mapped[str | None] = mapped_column(Text)

    farm: Mapped[Farm] = relationship(back_populates="sheds")
    batches: Mapped[list["Batch"]] = relationship(back_populates="shed", order_by="Batch.placement_date.desc()")


class Equipment(TimestampMixin, Base):
    __tablename__ = "equipment"
    __table_args__ = (check_in("status", EQUIPMENT_STATUSES),)
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    shed_id: Mapped[int | None] = mapped_column(ForeignKey("sheds.id", ondelete="SET NULL"), index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)  # feeder, drinker, fan, heater, generator, ...
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="working", server_default="working")
    serial_number: Mapped[str | None] = mapped_column(String(80))
    installed_on: Mapped[date | None] = mapped_column(Date)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)


class Batch(VersionedMixin, CreatedByMixin, TimestampMixin, Base):
    __tablename__ = "batches"
    __table_args__ = (
        UniqueConstraint("farm_id", "code", name="uq_batch_farm_code"),
        check_in("batch_type", BATCH_TYPES),
        check_in("contract_type", CONTRACT_TYPES, name="contract_type_allowed"),
        CheckConstraint("(contract_type = 'integration') = (batch_type = 'company')", name="contract_type_matches_batch_type"),
        check_nonneg_nullable("growing_charge_per_kg"),
        check_nonneg_nullable("lease_rent_amount"),
        check_in("status", BATCH_STATUSES),
        CheckConstraint("chicks_placed > 0", name="chicks_placed_positive"),
        CheckConstraint("batch_type <> 'company' OR company_id IS NOT NULL", name="company_batch_has_company"),
        CheckConstraint(
            "expected_end_date IS NULL OR expected_end_date >= placement_date", name="expected_end_after_placement"
        ),
        CheckConstraint("actual_end_date IS NULL OR actual_end_date >= placement_date", name="end_after_placement"),
        check_nonneg_nullable("chick_cost_per_bird"),
        check_nonneg_nullable("expected_mortality_pct"),
        check_nonneg_nullable("expected_final_weight_kg"),
        check_nonneg_nullable("expected_sale_price_per_kg"),
        check_nonneg_nullable("expected_feed_per_bird_g_day"),
        check_nonneg_nullable("expected_water_per_bird_ml_day"),
        # Only one active batch per shed at a time
        Index("uq_batch_one_active_per_shed", "shed_id", unique=True, postgresql_where=text("status = 'active'")),
        Index("ix_batches_farm_status", "farm_id", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False)
    shed_id: Mapped[int] = mapped_column(ForeignKey("sheds.id", ondelete="RESTRICT"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    batch_type: Mapped[str] = mapped_column(String(20), nullable=False)
    contract_type: Mapped[str] = mapped_column(String(20), nullable=False, default="own", server_default="own")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default="active")
    breed: Mapped[str | None] = mapped_column(String(80))
    chicks_placed: Mapped[int] = mapped_column(Integer, nullable=False)
    placement_date: Mapped[date] = mapped_column(Date, nullable=False)
    expected_end_date: Mapped[date | None] = mapped_column(Date)
    actual_end_date: Mapped[date | None] = mapped_column(Date)

    # Company / contract farming
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="RESTRICT"), index=True)
    contract_id: Mapped[int | None] = mapped_column(ForeignKey("contracts.id", ondelete="RESTRICT"), index=True)
    company_supplies_chicks: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    company_supplies_feed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    company_supplies_vet: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")

    # Independent farming
    chick_supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id", ondelete="SET NULL"))
    feed_supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id", ondelete="SET NULL"))
    chick_cost_per_bird: Mapped[Decimal | None] = mapped_column(Money)
    # Contract terms by type
    growing_charge_per_kg: Mapped[Decimal | None] = mapped_column(Money)  # integration: paid by the company per kg
    lease_rent_amount: Mapped[Decimal | None] = mapped_column(Money)  # leased: rent for this batch's shed

    # Plan / expectations (user-entered; always labelled "Estimated" in UI)
    expected_mortality_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    expected_final_weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    expected_sale_price_per_kg: Mapped[Decimal | None] = mapped_column(Money)
    expected_feed_per_bird_g_day: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    expected_water_per_bird_ml_day: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    scenario_assumptions: Mapped[dict | None] = mapped_column(JSONB)
    notes: Mapped[str | None] = mapped_column(Text)

    shed: Mapped[Shed] = relationship(back_populates="batches")
    company: Mapped["Company | None"] = relationship("Company", lazy="selectin", viewonly=True)  # noqa: F821
