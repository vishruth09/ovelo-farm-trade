from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedByMixin, Money, TimestampMixin
from app.models._common import check_in, check_nonneg_nullable

SEVERITIES = ("low", "medium", "high", "critical")
HEALTH_STATUSES = ("open", "monitoring", "resolved")


class HealthRecord(CreatedByMixin, TimestampMixin, Base):
    """Field observation by farm staff. Not a diagnosis."""

    __tablename__ = "health_records"
    __table_args__ = (
        check_in("severity", SEVERITIES),
        check_in("status", HEALTH_STATUSES),
        CheckConstraint("affected_count IS NULL OR affected_count >= 0", name="affected_nonneg"),
        Index("ix_health_batch_date", "batch_id", "observed_on"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    shed_id: Mapped[int] = mapped_column(ForeignKey("sheds.id", ondelete="CASCADE"), nullable=False)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"))
    observed_on: Mapped[date] = mapped_column(Date, nullable=False)
    symptoms: Mapped[str | None] = mapped_column(Text)
    observations: Mapped[str] = mapped_column(Text, nullable=False)
    affected_count: Mapped[int | None] = mapped_column(Integer)
    severity: Mapped[str] = mapped_column(String(10), nullable=False, default="medium", server_default="medium")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open", server_default="open")
    follow_up_date: Mapped[date | None] = mapped_column(Date)


class VeterinaryRecord(CreatedByMixin, TimestampMixin, Base):
    """Professional record authored by a veterinarian member of the farm."""

    __tablename__ = "veterinary_records"
    __table_args__ = (Index("ix_vet_batch_date", "batch_id", "visit_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    shed_id: Mapped[int | None] = mapped_column(ForeignKey("sheds.id", ondelete="CASCADE"))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"))
    health_record_id: Mapped[int | None] = mapped_column(ForeignKey("health_records.id", ondelete="SET NULL"))
    veterinarian_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    visit_date: Mapped[date] = mapped_column(Date, nullable=False)
    findings: Mapped[str] = mapped_column(Text, nullable=False)
    diagnosis: Mapped[str | None] = mapped_column(Text)  # professionally provided only
    recommendations: Mapped[str | None] = mapped_column(Text)
    follow_up_date: Mapped[date | None] = mapped_column(Date)
    follow_up_done: Mapped[bool] = mapped_column(default=False, server_default="false", nullable=False)


class MedicineRecord(CreatedByMixin, TimestampMixin, Base):
    __tablename__ = "medicine_records"
    __table_args__ = (
        check_in("kind", ("medicine", "vaccine", "supplement", "disinfectant")),
        check_nonneg_nullable("quantity"),
        check_nonneg_nullable("cost"),
        check_nonneg_nullable("withdrawal_days"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    shed_id: Mapped[int] = mapped_column(ForeignKey("sheds.id", ondelete="CASCADE"), nullable=False)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"), index=True)
    veterinary_record_id: Mapped[int | None] = mapped_column(ForeignKey("veterinary_records.id", ondelete="SET NULL"))
    inventory_item_id: Mapped[int | None] = mapped_column(ForeignKey("inventory_items.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="medicine", server_default="medicine")
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    dosage: Mapped[str | None] = mapped_column(String(120))
    route: Mapped[str | None] = mapped_column(String(40))  # water, feed, injection, spray, eye-drop
    administered_on: Mapped[date] = mapped_column(Date, nullable=False)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    unit: Mapped[str | None] = mapped_column(String(20))
    withdrawal_days: Mapped[int | None] = mapped_column(Integer)
    cost: Mapped[Decimal | None] = mapped_column(Money)
    notes: Mapped[str | None] = mapped_column(Text)
