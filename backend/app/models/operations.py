"""Daily operational records. Every record is tied to farm, shed and (usually) batch, and carries its
capture source so the UI can distinguish sensor/one-tap/voice/manual data."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, func,
)
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from app.db.base import Base, Money
from app.models._common import check_in, check_nonneg_nullable

SOURCES = ("manual", "one_tap", "voice", "photo", "sensor", "sync", "import")


class OperationRecordMixin:
    id: Mapped[int] = mapped_column(primary_key=True)
    record_date: Mapped[date] = mapped_column(Date, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual", server_default="manual")
    client_ref: Mapped[str | None] = mapped_column(String(64), unique=True)  # offline-sync idempotency
    notes: Mapped[str | None] = mapped_column(Text)

    @declared_attr
    def farm_id(cls) -> Mapped[int]:
        return mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False)

    @declared_attr
    def shed_id(cls) -> Mapped[int]:
        return mapped_column(ForeignKey("sheds.id", ondelete="CASCADE"), nullable=False)

    @declared_attr
    def batch_id(cls) -> Mapped[int | None]:
        return mapped_column(ForeignKey("batches.id", ondelete="CASCADE"))

    @declared_attr
    def created_by_id(cls) -> Mapped[int | None]:
        return mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    @declared_attr
    def __table_args__(cls):
        return (
            Index(f"ix_{cls.__tablename__}_batch_date", "batch_id", "record_date"),
            Index(f"ix_{cls.__tablename__}_farm_date", "farm_id", "record_date"),
            check_in("source", SOURCES),
            *getattr(cls, "__extra_args__", ()),
        )


class MortalityRecord(OperationRecordMixin, Base):
    __tablename__ = "mortality_records"
    __extra_args__ = (
        CheckConstraint("count > 0", name="count_positive"),
        CheckConstraint("batch_id IS NOT NULL", name="batch_required"),
    )
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    cause: Mapped[str | None] = mapped_column(String(120))  # as observed by user (not an AI diagnosis)
    observations: Mapped[str | None] = mapped_column(Text)
    treatment: Mapped[str | None] = mapped_column(Text)
    follow_up_date: Mapped[date | None] = mapped_column(Date)


BIRD_EVENTS = ("sale", "cull", "transfer_in", "transfer_out", "adjustment_in", "adjustment_out")


class BirdRecord(OperationRecordMixin, Base):
    """Bird population changes other than mortality (sales, culls, transfers, count corrections)."""

    __tablename__ = "bird_records"
    __extra_args__ = (
        check_in("event_type", BIRD_EVENTS),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("batch_id IS NOT NULL", name="batch_required"),
        check_nonneg_nullable("total_weight_kg"),
    )
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    total_weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))


FEED_ENTRY_TYPES = ("received", "consumed", "adjustment_in", "adjustment_out")


class FeedRecord(OperationRecordMixin, Base):
    __tablename__ = "feed_records"
    __extra_args__ = (
        check_in("entry_type", FEED_ENTRY_TYPES),
        CheckConstraint("quantity_kg > 0", name="quantity_positive"),
        check_nonneg_nullable("unit_cost"),
        check_nonneg_nullable("total_cost"),
    )
    entry_type: Mapped[str] = mapped_column(String(20), nullable=False)
    quantity_kg: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    feed_type: Mapped[str | None] = mapped_column(String(60))  # pre-starter / starter / finisher / layer mash ...
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id", ondelete="SET NULL"))
    lot_number: Mapped[str | None] = mapped_column(String(60))
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    total_cost: Mapped[Decimal | None] = mapped_column(Money)
    company_supplied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    inventory_item_id: Mapped[int | None] = mapped_column(ForeignKey("inventory_items.id", ondelete="SET NULL"))


WATER_AVAILABILITY = ("ok", "low", "none")
WATER_ISSUES = ("none", "leak", "blockage", "low_pressure", "contamination", "pump_failure", "other")


class WaterRecord(OperationRecordMixin, Base):
    __tablename__ = "water_records"
    __extra_args__ = (
        check_in("availability", WATER_AVAILABILITY),
        check_in("issue", WATER_ISSUES),
        check_nonneg_nullable("consumption_litres"),
    )
    availability: Mapped[str] = mapped_column(String(10), nullable=False, default="ok", server_default="ok")
    consumption_litres: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    line_cleaned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    issue: Mapped[str] = mapped_column(String(20), nullable=False, default="none", server_default="none")


class EnvironmentRecord(OperationRecordMixin, Base):
    __tablename__ = "environment_records"
    __extra_args__ = (
        CheckConstraint("temperature_c IS NULL OR temperature_c BETWEEN -30 AND 70", name="temp_plausible"),
        CheckConstraint("humidity_pct IS NULL OR humidity_pct BETWEEN 0 AND 100", name="humidity_range"),
        check_nonneg_nullable("ammonia_ppm"),
        check_nonneg_nullable("co2_ppm"),
        CheckConstraint(
            "temperature_c IS NOT NULL OR humidity_pct IS NOT NULL OR ammonia_ppm IS NOT NULL OR co2_ppm IS NOT NULL",
            name="has_measurement",
        ),
    )
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    temperature_c: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    humidity_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    ammonia_ppm: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))
    co2_ppm: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    sensor_id: Mapped[int | None] = mapped_column(ForeignKey("sensors.id", ondelete="SET NULL"))


class WeightRecord(OperationRecordMixin, Base):
    __tablename__ = "weight_records"
    __extra_args__ = (
        CheckConstraint("sample_size > 0", name="sample_positive"),
        CheckConstraint("total_weight_kg > 0", name="weight_positive"),
        CheckConstraint("batch_id IS NOT NULL", name="batch_required"),
    )
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False)
    total_weight_kg: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    average_weight_kg: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    age_days: Mapped[int | None] = mapped_column(Integer)


CLEANING_AREAS = ("shed", "drinkers", "feeders", "litter", "equipment", "surroundings")


class CleaningRecord(OperationRecordMixin, Base):
    __tablename__ = "cleaning_records"
    __extra_args__ = (check_in("area", CLEANING_AREAS),)
    area: Mapped[str] = mapped_column(String(20), nullable=False)
