"""Single entry point for creating daily operation records (REST, one-tap, voice-confirm and offline sync).

Validates batch/shed consistency server-side, applies idempotency via client_ref, links inventory movements,
and triggers alert evaluation for the affected batch."""
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import FarmAccess, get_batch_in_farm, get_shed_in_farm
from app.core.errors import DomainError
from app.core.permissions import CAP_OPS
from app.models import (
    Batch, BirdRecord, CleaningRecord, EnvironmentRecord, Expense, FeedRecord, MortalityRecord, Supplier, WaterRecord,
    WeightRecord,
)
from app.models.operations import BIRD_EVENTS, CLEANING_AREAS, FEED_ENTRY_TYPES, WATER_AVAILABILITY, WATER_ISSUES
from app.services import audit
from app.services.inventory import adjust_stock

Source = Literal["manual", "one_tap", "voice", "photo", "sensor", "sync"]


class OpBase(BaseModel):
    shed_id: int
    batch_id: int | None = None
    record_date: date = Field(default_factory=date.today)
    notes: str | None = Field(default=None, max_length=2000)
    source: Source = "manual"
    client_ref: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_\-:.]+$")

    @model_validator(mode="after")
    def _not_future(self):
        if self.record_date > date.today():
            raise ValueError("Records cannot be dated in the future")
        return self


class MortalityIn(OpBase):
    count: int = Field(gt=0, le=1_000_000)
    cause: str | None = Field(default=None, max_length=120)
    observations: str | None = None
    treatment: str | None = None
    follow_up_date: date | None = None


class BirdIn(OpBase):
    event_type: Literal[BIRD_EVENTS]  # type: ignore[valid-type]
    quantity: int = Field(gt=0, le=1_000_000)
    total_weight_kg: Decimal | None = Field(default=None, ge=0)


class FeedIn(OpBase):
    entry_type: Literal[FEED_ENTRY_TYPES]  # type: ignore[valid-type]
    quantity_kg: Decimal = Field(gt=0, le=10_000_000)
    feed_type: str | None = Field(default=None, max_length=60)
    supplier_id: int | None = None
    lot_number: str | None = Field(default=None, max_length=60)
    unit_cost: Decimal | None = Field(default=None, ge=0)
    total_cost: Decimal | None = Field(default=None, ge=0)
    company_supplied: bool = False
    inventory_item_id: int | None = None
    record_expense: bool = Field(default=False, description="Also record an expense for purchased feed")


class WaterIn(OpBase):
    availability: Literal[WATER_AVAILABILITY] = "ok"  # type: ignore[valid-type]
    consumption_litres: Decimal | None = Field(default=None, ge=0)
    line_cleaned: bool = False
    issue: Literal[WATER_ISSUES] = "none"  # type: ignore[valid-type]


class EnvironmentIn(OpBase):
    measured_at: datetime | None = None
    temperature_c: Decimal | None = Field(default=None, ge=-30, le=70)
    humidity_pct: Decimal | None = Field(default=None, ge=0, le=100)
    ammonia_ppm: Decimal | None = Field(default=None, ge=0)
    co2_ppm: Decimal | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _has_value(self):
        if all(v is None for v in (self.temperature_c, self.humidity_pct, self.ammonia_ppm, self.co2_ppm)):
            raise ValueError("Enter at least one measurement")
        return self


class WeightIn(OpBase):
    sample_size: int = Field(gt=0, le=100_000)
    total_weight_kg: Decimal = Field(gt=0)

    @model_validator(mode="after")
    def _plausible(self):
        if self.total_weight_kg / self.sample_size > 50:
            raise ValueError("Average weight above 50 kg per bird is not plausible; check the values")
        return self


class CleaningIn(OpBase):
    area: Literal[CLEANING_AREAS]  # type: ignore[valid-type]


OP_TYPES: dict[str, tuple[type[OpBase], type, bool]] = {
    # kind: (schema, model, batch_required)
    "mortality": (MortalityIn, MortalityRecord, True),
    "birds": (BirdIn, BirdRecord, True),
    "feed": (FeedIn, FeedRecord, False),
    "water": (WaterIn, WaterRecord, False),
    "environment": (EnvironmentIn, EnvironmentRecord, False),
    "weight": (WeightIn, WeightRecord, True),
    "cleaning": (CleaningIn, CleaningRecord, False),
}

OpPayload = Annotated[MortalityIn | BirdIn | FeedIn | WaterIn | EnvironmentIn | WeightIn | CleaningIn, Field()]


def _resolve_batch(db: Session, access: FarmAccess, data: OpBase, required: bool) -> Batch | None:
    shed = get_shed_in_farm(db, access, data.shed_id)
    if data.batch_id:
        batch = get_batch_in_farm(db, access, data.batch_id)
        if batch.shed_id != shed.id:
            raise DomainError("Batch is not in this shed")
    else:
        batch = db.scalar(select(Batch).where(Batch.shed_id == shed.id, Batch.status == "active"))
    if required and not batch:
        raise DomainError("No active batch in this shed")
    if batch:
        if batch.status not in ("active", "completed"):
            raise DomainError(f"Batch {batch.code} is {batch.status}; records cannot be added")
        if data.record_date < batch.placement_date:
            raise DomainError("Record date is before the batch placement date")
    return batch


def create_operation(db: Session, access: FarmAccess, kind: str, data: OpBase) -> tuple[object, bool]:
    """Returns (record, created). If client_ref was already used, returns the existing record (created=False)."""
    access.require(CAP_OPS)
    schema, model, batch_required = OP_TYPES[kind]
    if data.client_ref:
        existing = db.scalar(select(model).where(model.client_ref == data.client_ref))
        if existing:
            if existing.farm_id != access.farm.id:
                raise DomainError("client_ref already used")
            return existing, False
    batch = _resolve_batch(db, access, data, batch_required)
    values = data.model_dump(exclude={"record_expense"})
    values["batch_id"] = batch.id if batch else None
    rec = None

    if kind == "mortality" and batch:
        from app.services.metrics import batch_stats
        live = batch_stats(db, [batch])[batch.id].live_birds
        if data.count > live:
            raise DomainError(f"Mortality ({data.count}) exceeds live birds ({live})")
    if kind == "birds" and batch and data.event_type in ("sale", "cull", "transfer_out", "adjustment_out"):
        from app.services.metrics import batch_stats
        live = batch_stats(db, [batch])[batch.id].live_birds
        if data.quantity > live:
            raise DomainError(f"Quantity ({data.quantity}) exceeds live birds ({live})")
    if kind == "weight":
        values["average_weight_kg"] = (data.total_weight_kg / data.sample_size).quantize(Decimal("0.0001"),
                                                                                       ROUND_HALF_UP)
        values["age_days"] = (data.record_date - batch.placement_date).days
    if kind == "environment":
        values["measured_at"] = data.measured_at or datetime.now(timezone.utc)
    if kind == "feed":
        if data.supplier_id:
            s = db.get(Supplier, data.supplier_id)
            if not s or s.farm_id != access.farm.id:
                raise DomainError("Supplier not found on this farm")
        if data.unit_cost is not None and data.total_cost is None:
            values["total_cost"] = (data.unit_cost * data.quantity_kg).quantize(Decimal("0.01"), ROUND_HALF_UP)

    rec = model(farm_id=access.farm.id, created_by_id=access.user.id, **values)
    db.add(rec)
    db.flush()

    if kind == "feed" and data.inventory_item_id:
        delta = data.quantity_kg if data.entry_type in ("received", "adjustment_in") else -data.quantity_kg
        txn_type = {"received": "purchase", "consumed": "consumption"}.get(data.entry_type, "adjustment")
        adjust_stock(db, item_id=data.inventory_item_id, farm_id=access.farm.id, delta=delta, txn_type=txn_type,
                     user_id=access.user.id, unit_cost=data.unit_cost, batch_id=rec.batch_id, shed_id=rec.shed_id,
                     supplier_id=data.supplier_id, reference=f"feed_record:{rec.id}",
                     client_ref=f"{data.client_ref}:inv" if data.client_ref else None)
    if (kind == "feed" and data.record_expense and data.entry_type == "received" and not data.company_supplied
            and values.get("total_cost")):
        db.add(Expense(farm_id=access.farm.id, batch_id=rec.batch_id, shed_id=rec.shed_id,
                       supplier_id=data.supplier_id, category="feed", amount=values["total_cost"],
                       expense_date=data.record_date, description=f"Feed received ({data.quantity_kg} kg)",
                       created_by_id=access.user.id))

    audit.record(db, user_id=access.user.id, action=f"{kind}.create", entity_type=model.__tablename__,
                 entity_id=rec.id, farm_id=access.farm.id, after=audit.snapshot(rec))
    db.flush()
    if batch and kind in ("mortality", "environment", "feed", "water"):
        from app.services.alerts import evaluate_batch
        evaluate_batch(db, batch)
    return rec, True
